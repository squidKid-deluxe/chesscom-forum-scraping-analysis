#!/usr/bin/env python3
"""
Download every comment from a chess.com club forum topic.

Fields per comment: timestamp, username, reactions, and content
(plus comment id, comment number, quote blocks, vote count, permalink).

Usage:
    python scrape_forum_comments.py https://www.chess.com/clubs/forum/view/goal-25-000-comments
    python scrape_forum_comments.py goal-25-000-comments -o 25k.json
    python scrape_forum_comments.py goal-25-000-comments --csv 25k.csv
    python scrape_forum_comments.py goal-25-000-comments --max-pages 2

Incremental updates (re-run without --full):
    python scrape_forum_comments.py goal-25-000-comments
    # Loads 25k_comments.json, fetches only pages with new comments,
    # appends them, re-sorts, and overwrites the file.

Full re-scrape (ignore existing file):
    python scrape_forum_comments.py goal-25-000-comments --full

Authentication:
    The script prompts for your CHESSCOM_REMEMBERME cookie with getpass (hidden,
    not stored on disk) and mints a session, same as scrape_forum.py.

        python scrape_forum_comments.py <topic-url>
        CHESSCOM_REMEMBERME cookie (blank = anonymous): ********

    Non-interactive:
        --rememberme VALUE     seed cookie (or env CHESS_COM_REMEMBERME)
        --anonymous            skip the prompt

Reactions come from chess.com's reactions-service (max 20 content ids per
request, so one call per page). The summary endpoint is public, but the forum
pages themselves need a logged-in club member's cookie.

Output (JSON by default):
    {
      "topic": "GOAL 25,000 COMMENTS",
      "slug": "goal-25-000-comments",
      "source_url": "https://www.chess.com/clubs/forum/view/goal-25-000-comments",
      "total_pages": 487,
      "pages_fetched": 487,
      "count": 9735,
      "comments": [
        {
          "number": 9721,
          "comment_id": 136462137,
          "username": "lw2021",
          "timestamp": "2026-11-16T15:17:04",
          "timestamp_raw": "Nov 16, 2026, 3:17:04 PM",
          "content": "...",
          "quoted": [{"username": "...", "text": "..."}],
          "reactions": {"laugh": 1},
          "reactions_total": 1,
          "votes": 0,
          "permalink": "https://www.chess.com/clubs/forum/view/<slug>?page=487#comment-136462137"
        }
      ]
    }
"""

import argparse
import csv
import getpass
import json
import os
import re
import sys
import time

import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

from parse_forum import parse_dt
from scrape_forum import (
    BASE,
    authenticate,
    build_session,
    normalize_rememberme,
)

REACTIONS_URL = f"{BASE}/service/reactions-service/summaries"
MAX_REACTIONS_PER_REQUEST = 20
MAX_PAGES_SAFETY = 20000


def topic_slug_from_input(value: str) -> str:
    """Accept a topic URL or bare slug; return the slug."""
    match = re.search(r"/clubs/forum/view/([^/?#]+)", value)
    if match:
        return match.group(1)
    if "/" in value or " " in value:
        raise ValueError(
            f"Invalid topic input '{value}'. Pass a topic URL "
            "(https://www.chess.com/clubs/forum/view/<slug>) or just the slug."
        )
    return value


def page_url(slug: str, page: int) -> str:
    return f"{BASE}/clubs/forum/view/{slug}?page={page}"


def block_text(node) -> str:
    """Text of a block element, keeping <br> line breaks."""
    for br in node.find_all("br"):
        br.replace_with("\n")
    text = node.get_text(" ", strip=False)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def parse_body(body) -> tuple[str, list[dict]]:
    """Split a comment body into its own text and any quoted blocks."""
    if body is None:
        return "", []

    quotes = []
    for quote in body.find_all("div", class_="fquote", recursive=False):
        user = quote.select_one(".quoted-user")
        text = quote.select_one(".quoted-text")
        username = block_text(user) if user else ""
        username = re.sub(r"\s*wrote:\s*$", "", username).strip() or None
        quotes.append({"username": username, "text": block_text(text) if text else ""})

    parts = []
    for child in body.find_all(recursive=False):
        classes = child.get("class") or []
        if "fquote" in classes or any(c.startswith("reactions-") for c in classes):
            continue
        text = block_text(child)
        if text:
            parts.append(text)
    return "\n\n".join(parts), quotes


def parse_comment(post, slug: str, page: int) -> dict:
    """Turn one div.comment-post-component into a comment dict."""
    raw_id = post.get("id", "")
    comment_id = None
    if raw_id.startswith("comment-"):
        try:
            comment_id = int(raw_id.split("-", 1)[1])
        except ValueError:
            comment_id = None

    number = None
    number_el = post.select_one("span.comment-post-actions-number")
    if number_el:
        match = re.search(r"\d+", number_el.get_text(strip=True))
        if match:
            number = int(match.group(0))

    username = None
    user_el = post.select_one(".cc-user-block-component[data-username]")
    if user_el:
        username = user_el.get("data-username")
    if not username:
        name_el = post.select_one(".cc-user-username-component")
        if name_el:
            username = name_el.get_text(strip=True) or None
    if not username:
        avatar = post.select_one("a.comment-post-avatar[title]")
        if avatar:
            username = avatar.get("title") or None

    timestamp = None
    timestamp_raw = None
    time_el = post.select_one("span.comment-post-actions-time span[title]")
    if time_el:
        timestamp_raw = time_el.get("title")
        timestamp = parse_dt(timestamp_raw)

    votes = None
    vote_el = post.select_one("span.vote-container-count")
    if vote_el:
        vote_text = vote_el.get_text(strip=True)
        if vote_text.lstrip("-").isdigit():
            votes = int(vote_text)

    content, quotes = parse_body(post.select_one("div.comment-post-body"))

    content_el = post.select_one("div.reactions-multiple-contents[data-content-id]")
    content_id = content_el.get("data-content-id") if content_el else None

    permalink = None
    if comment_id is not None:
        permalink = f"{page_url(slug, page)}#comment-{comment_id}"

    return {
        "number": number,
        "comment_id": comment_id,
        "username": username,
        "timestamp": timestamp,
        "timestamp_raw": timestamp_raw,
        "content": content,
        "quoted": quotes,
        "votes": votes,
        "permalink": permalink,
        "content_id": content_id,
    }


def parse_page(html: str, slug: str, page: int) -> dict:
    soup = BeautifulSoup(html, "lxml")

    title = None
    header = soup.select_one("header.forums-single-header")
    if header:
        title = header.get_text(" ", strip=True)
    if not title:
        h1 = soup.select_one("h1")
        if h1:
            title = h1.get_text(" ", strip=True)
    if not title and soup.title:
        title = re.split(r"\s+-\s+Chess Forums", soup.title.get_text(strip=True))[0]

    total_pages = None
    pagination = soup.select_one("div[data-total-pages]")
    if pagination:
        try:
            total_pages = int(pagination["data-total-pages"])
        except (KeyError, ValueError):
            total_pages = None

    comments = [
        parse_comment(post, slug, page)
        for post in soup.select("div.comment-post-component")
    ]

    return {"title": title, "total_pages": total_pages, "comments": comments}


def get_with_retry(session: requests.Session, url: str, **kwargs) -> requests.Response:
    """Retry the transient failures a long crawl actually hits."""
    for attempt in range(3):
        resp = session.get(url, **kwargs)
        if resp.status_code not in (429, 503):
            break
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    return resp


def fetch_page(session: requests.Session, slug: str, page: int) -> requests.Response:
    url = page_url(slug, page)
    resp = get_with_retry(session, url, timeout=30)
    resp.raise_for_status()
    if "/clubs/forum/view/" not in resp.url:
        if re.search(r"/forum/?$", resp.url):
            raise RuntimeError(
                f"topic '{slug}' does not exist (redirected to {resp.url}); "
                "check the slug."
            )
        raise RuntimeError(
            f"page {page} redirected to {resp.url}. The topic is private: pass a "
            "valid CHESSCOM_REMEMBERME cookie from a club member."
        )
    return resp


def fetch_reactions(session: requests.Session, content_ids: list[str], referer: str) -> dict:
    """Map content id -> {reaction name: count}. API accepts at most 20 ids."""
    summaries = {}
    unique_ids = list(dict.fromkeys(cid for cid in content_ids if cid))
    headers = {"accept": "application/json", "referer": referer}

    for start in range(0, len(unique_ids), MAX_REACTIONS_PER_REQUEST):
        chunk = unique_ids[start:start + MAX_REACTIONS_PER_REQUEST]
        resp = get_with_retry(
            session,
            REACTIONS_URL,
            params=[("content[]", cid) for cid in chunk],
            headers=headers,
            timeout=30,
        )
        resp.raise_for_status()
        for item in resp.json():
            counts = {
                entry["reaction"]: entry["count"]
                for entry in item.get("summary", [])
                if entry.get("count")
            }
            summaries[item["content"]] = counts
    return summaries


def crawl(
    session: requests.Session,
    slug: str,
    max_pages: int | None,
    delay: float,
    existing_comments: list[dict] | None = None,
    seen_ids: set | None = None,
    prev_pages_fetched: int | None = None,
) -> dict:
    """
    Crawl pages oldest-first (page 1 = oldest, last page = newest).

    Chess.com club forums are append-only: new comments are added to the end
    of the thread, appearing on new tail pages. Page 1 never changes.

    If `existing_comments` is passed, those are kept and we start fetching
    from `prev_pages_fetched + 1`. We use `total_pages` from the page HTML
    as a hard stop, and break early if a page returns no new comments
    (which happens when chess.com serves page 1 content for out-of-bounds
    pages). Newly found comments are merged in and the result is re-sorted
    by comment number.
    """
    comments = list(existing_comments or [])
    seen_ids = seen_ids or set()
    pages_fetched = 0
    total_pages = None
    title = None
    # Self-heal: if prev_pages_fetched looks wrong (e.g. a prior incremental
    # run only fetched page 1), estimate it from the comment count.
    # Chess.com forum pages hold roughly 20 comments each.
    if prev_pages_fetched and prev_pages_fetched * 15 < len(comments):
        prev_pages_fetched = max(prev_pages_fetched, len(comments) // 20)
    page = (prev_pages_fetched or 0) + 1
    new_total = 0

    with tqdm(desc="Pages", unit="page", dynamic_ncols=True) as bar:
        while page <= MAX_PAGES_SAFETY:
            if max_pages is not None and pages_fetched >= max_pages:
                break

            # Hard stop: if we know total_pages and we've gone past it, stop
            # before fetching (avoids requesting out-of-bounds pages that
            # chess.com serves as page 1 content).
            if total_pages and page > total_pages:
                break

            resp = fetch_page(session, slug, page)
            data = parse_page(resp.text, slug, page)

            if title is None:
                title = data["title"]
            if data["total_pages"]:
                # Only raise total_pages; out-of-bounds pages serve page 1
                # HTML with a stale/lower total_pages value.
                if total_pages is None or data["total_pages"] > total_pages:
                    total_pages = data["total_pages"]
                if total_pages:
                    bar.total = total_pages

            if not data["comments"]:
                # No comments on this page: nothing further to fetch.
                break

            # Only fetch reactions for comments we haven't seen yet.
            new_comments = []
            for comment in data["comments"]:
                key = (
                    ("id", comment["comment_id"])
                    if comment["comment_id"] is not None
                    else ("number", comment["number"])
                )
                if key not in seen_ids:
                    new_comments.append(comment)

            if new_comments:
                reactions = fetch_reactions(
                    session,
                    [c["content_id"] for c in new_comments],
                    resp.url,
                )
                for comment in new_comments:
                    content_id = comment.pop("content_id")
                    key = (
                        ("id", comment["comment_id"])
                        if comment["comment_id"] is not None
                        else ("number", comment["number"])
                    )
                    comment["reactions"] = reactions.get(content_id, {})
                    comment["reactions_total"] = sum(comment["reactions"].values())
                    seen_ids.add(key)
                    comments.append(comment)
                    new_total += 1
            else:
                # No new comments on this page. Since the forum is append-only
                # and we're walking the tail, this means we've gone past the
                # last page (chess.com serves page 1 content for out-of-
                # bounds pages, all of which are already seen). Stop.
                break

            pages_fetched += 1
            bar.update(1)
            bar.set_postfix_str(f"{len(comments)} comments (+{new_total} new)")

            page += 1
            if delay:
                time.sleep(delay)

    comments.sort(key=lambda c: (c["number"] is None, c["number"] or 0, c["comment_id"] or 0))

    return {
        "topic": title,
        "slug": slug,
        "source_url": page_url(slug, 1),
        "total_pages": total_pages,
        "pages_fetched": prev_pages_fetched + pages_fetched if prev_pages_fetched else pages_fetched,
        "count": len(comments),
        "comments": comments,
    }


def cookie_value(raw: str) -> str | None:
    """Accept a bare value, NAME=value, or a whole Cookie header."""
    raw = (raw or "").strip()
    match = re.search(r"(?:^|;\s*)CHESSCOM_REMEMBERME=([^;]+)", raw)
    if match:
        raw = match.group(1)
    return normalize_rememberme(raw)


def resolve_rememberme(args: argparse.Namespace) -> str | None:
    value = args.rememberme or os.environ.get("CHESS_COM_REMEMBERME")
    if value:
        return cookie_value(value)
    if args.anonymous:
        return None
    if sys.stdin.isatty():
        try:
            entered = getpass.getpass("CHESSCOM_REMEMBERME cookie (blank = anonymous): ")
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return None
        return cookie_value(entered)
    return None


def reactions_to_text(reactions: dict) -> str:
    return ", ".join(
        f"{name}:{count}"
        for name, count in sorted(reactions.items(), key=lambda kv: (-kv[1], kv[0]))
    )


def write_csv(path: str, comments: list[dict]) -> None:
    fields = [
        "number", "comment_id", "username", "timestamp", "timestamp_raw",
        "content", "quoted", "reactions", "reactions_total", "votes", "permalink",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for comment in comments:
            row = dict(comment)
            row["quoted"] = json.dumps(comment["quoted"], ensure_ascii=False)
            row["reactions"] = reactions_to_text(comment["reactions"])
            writer.writerow(row)


def main():
    ap = argparse.ArgumentParser(
        description="Download every comment from a chess.com club forum topic."
    )
    ap.add_argument("topic", help="Topic URL or slug (e.g. goal-25-000-comments)")
    ap.add_argument("-o", "--output", default=None, help="JSON output path (default: <slug>_comments.json)")
    ap.add_argument("--csv", metavar="PATH", default=None, help="Also write comments to a CSV file")
    ap.add_argument("--max-pages", type=int, default=None, help="Stop after N pages (safety cap)")
    ap.add_argument("--delay", type=float, default=0.5, help="Seconds between page requests")
    ap.add_argument("--rememberme", default=None, help="CHESSCOM_REMEMBERME seed (or env CHESS_COM_REMEMBERME)")
    ap.add_argument("--anonymous", action="store_true", help="Skip the auth prompt")
    ap.add_argument("--full", action="store_true", help="Ignore any existing output file and re-scrape all pages")
    args = ap.parse_args()

    try:
        slug = topic_slug_from_input(args.topic)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)

    output = args.output or f"{slug}_comments.json"
    rememberme = resolve_rememberme(args)
    session = build_session(rememberme)

    # Load existing output for incremental updates.
    existing_comments: list[dict] = []
    seen_ids: set = set()
    prev_pages_fetched: int | None = None
    if not args.full and os.path.exists(output):
        try:
            with open(output, encoding="utf-8") as f:
                prior = json.load(f)
            existing_comments = prior.get("comments", [])
            prev_pages_fetched = prior.get("pages_fetched")
            # Self-heal: if pages_fetched looks wrong (e.g. a prior incremental
            # run only fetched page 1), estimate it from the comment count.
            # Chess.com forum pages hold roughly 20 comments each.
            if prev_pages_fetched and prev_pages_fetched * 15 < len(existing_comments):
                prev_pages_fetched = max(
                    prev_pages_fetched, len(existing_comments) // 20
                )
            for c in existing_comments:
                key = (
                    ("id", c["comment_id"])
                    if c.get("comment_id") is not None
                    else ("number", c.get("number"))
                )
                seen_ids.add(key)
            print(
                f"Loaded {len(existing_comments)} existing comments from {output} "
                f"(was {prev_pages_fetched} pages fetched); checking for new ones...",
                file=sys.stderr,
            )
        except (json.JSONDecodeError, OSError) as e:
            print(f"Warning: could not read existing output ({e}); re-scraping all pages.",
                  file=sys.stderr)

    try:
        if rememberme:
            authenticate(session)
        result = crawl(
            session, slug, args.max_pages, args.delay,
            existing_comments=existing_comments,
            seen_ids=seen_ids,
            prev_pages_fetched=prev_pages_fetched,
        )
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    new_count = result["count"] - len(existing_comments)
    with open(output, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(
        f"Wrote {result['count']} comments ({new_count} new) from "
        f"{result['pages_fetched']} page(s) to {output}",
        file=sys.stderr,
    )

    if not result["count"]:
        print(
            "Warning: parsed 0 comments. The topic may be private (needs a "
            "remember-me cookie) or the slug may be wrong.",
            file=sys.stderr,
        )
        sys.exit(2)

    if args.csv:
        write_csv(args.csv, result["comments"])
        print(f"Wrote CSV to {args.csv}", file=sys.stderr)


if __name__ == "__main__":
    main()
