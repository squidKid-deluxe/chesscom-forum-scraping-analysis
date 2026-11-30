#!/usr/bin/env python3
"""
Crawl every page of a chess.com club forum and collect all topics.

Usage:
    python scrape_forum.py https://www.chess.com/clubs/forum/improvers
    python scrape_forum.py https://www.chess.com/clubs/forum/improvers -o improvers.json
    python scrape_forum.py https://www.chess.com/clubs/forum/improvers --csv improvers.csv
    python scrape_forum.py improvers --max-pages 3

Authentication (optional, for private clubs):
    The script prompts for your CHESSCOM_REMEMBERME cookie with getpass (hidden,
    not stored on disk) and mints a session, same as club_online_pct.py.

        python scrape_forum.py https://www.chess.com/clubs/forum/some-private-club
        CHESSCOM_REMEMBERME cookie (blank = anonymous): ********

    Non-interactive:
        --rememberme VALUE     seed cookie (or env CHESS_COM_REMEMBERME)
        --anonymous            skip the prompt

Output structure (JSON by default):
    {
      "club": "American Team Of Chess",
      "source_url": "https://www.chess.com/clubs/forum/american-team-of-chess",
      "pages_fetched": 19,
      "count": 380,
      "topics": [ { title, poster, posted_at, topic, url, comments,
                    description, last_comment_by, last_comment_at }, ... ]
    }
"""

import argparse
import getpass
import json
import os
import re
import sys
import time
from urllib.parse import urljoin

import requests
from tqdm import tqdm

from parse_forum import parse_forum

BASE = "https://www.chess.com"
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
)
HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "en-US,en;q=0.9",
    "user-agent": UA,
}


def normalize_rememberme(value: str) -> str | None:
    value = (value or "").strip()
    if value.lower().startswith("chesscom_rememberme="):
        value = value.split("=", 1)[1].strip()
    return value or None


def build_session(rememberme: str | None) -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    if rememberme:
        session.cookies.set("CHESSCOM_REMEMBERME", rememberme, domain="www.chess.com")
    return session


def authenticate(session: requests.Session) -> None:
    """GET / to mint ACCESS_TOKEN + PHPSESSID from the remember-me seed."""
    session.get(f"{BASE}/", timeout=30).raise_for_status()
    names = {c.name for c in session.cookies if c.domain.endswith("chess.com")}
    if "ACCESS_TOKEN" not in names:
        raise RuntimeError(
            "no ACCESS_TOKEN issued - CHESSCOM_REMEMBERME seed is invalid "
            "(log in again in a browser and copy a fresh cookie)"
        )


def club_slug_from_input(club_input: str) -> str:
    """Accept a full forum URL, a bare slug, or a /club/... URL; return the slug."""
    m = re.search(r"/clubs/forum/([^/?#]+)", club_input)
    if m:
        return m.group(1)
    m = re.search(r"/club/([^/?#]+)", club_input)
    if m:
        return m.group(1)
    if "/" in club_input or " " in club_input:
        raise ValueError(
            f"Invalid club input '{club_input}'. Pass a forum URL "
            "(https://www.chess.com/clubs/forum/<slug>) or just the slug."
        )
    return club_input


def page_url(slug: str, page: int) -> str:
    return f"{BASE}/clubs/forum/{slug}?page={page}"


def next_page_url(soup, current_url: str) -> str | None:
    """Return the 'Next Page' href, or None if this is the last page."""
    for a in soup.select('a[aria-label="Next Page"]'):
        href = a.get("href")
        if href:
            return urljoin(current_url, href)
    return None


def resolve_rememberme(args: argparse.Namespace) -> str | None:
    value = args.rememberme or os.environ.get("CHESS_COM_REMEMBERME")
    if value:
        return normalize_rememberme(value)
    if args.anonymous:
        return None
    if sys.stdin.isatty():
        try:
            entered = getpass.getpass("CHESSCOM_REMEMBERME cookie (blank = anonymous): ")
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return None
        return normalize_rememberme(entered)
    return None


def crawl(session: requests.Session, slug: str, max_pages: int | None, delay: float):
    """Walk pages starting at page 1, following 'Next Page' until it's gone."""
    from bs4 import BeautifulSoup

    topics = []
    club = None
    source_url = page_url(slug, 1)
    pages_fetched = 0
    visited = set()

    with tqdm(desc="Pages", unit="page", dynamic_ncols=True) as pbar:
        url = source_url
        while url and url not in visited:
            if max_pages is not None and pages_fetched >= max_pages:
                break
            visited.add(url)

            resp = session.get(url, timeout=30)
            resp.raise_for_status()

            data = parse_forum(resp.text)
            if club is None:
                club = data["topic"]
            topics.extend(data["rows"])
            pages_fetched += 1

            pbar.set_postfix_str(f"{len(topics)} topics")
            pbar.update(1)

            soup = BeautifulSoup(resp.text, "lxml")
            next_url = next_page_url(soup, url)
            if not next_url:
                break
            url = next_url
            if delay:
                time.sleep(delay)

    # Newest first. Missing timestamps become "" and sort last under reverse=True.
    topics.sort(key=lambda r: r.get("posted_at") or "", reverse=True)

    return {
        "club": club,
        "source_url": source_url,
        "pages_fetched": pages_fetched,
        "count": len(topics),
        "topics": topics,
    }


def main():
    ap = argparse.ArgumentParser(description="Crawl all pages of a chess.com club forum.")
    ap.add_argument("club", help="Forum URL or club slug (e.g. improvers)")
    ap.add_argument("-o", "--output", default=None, help="JSON output path (default: <slug>.json)")
    ap.add_argument("--csv", metavar="PATH", default=None, help="Also write topics to a CSV file")
    ap.add_argument("--max-pages", type=int, default=None, help="Stop after N pages (safety cap)")
    ap.add_argument("--delay", type=float, default=0.5, help="Seconds between page requests")
    ap.add_argument("--rememberme", default=None, help="CHESSCOM_REMEMBERME seed (or env CHESS_COM_REMEMBERME)")
    ap.add_argument("--anonymous", action="store_true", help="Skip the auth prompt")
    args = ap.parse_args()

    slug = club_slug_from_input(args.club)
    output = args.output or f"{slug}.json"

    rememberme = resolve_rememberme(args)
    session = build_session(rememberme)

    try:
        if rememberme:
            authenticate(session)
        result = crawl(session, slug, args.max_pages, args.delay)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    with open(output, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(f"Wrote {result['count']} topics from {result['pages_fetched']} page(s) to {output}", file=sys.stderr)

    if not result["count"]:
        print(
            "Warning: parsed 0 topics. The club forum may be private (needs a "
            "remember-me cookie) or the slug may be wrong.",
            file=sys.stderr,
        )
        sys.exit(2)

    if args.csv:
        import csv

        fields = ["title", "poster", "posted_at", "topic", "comments",
                  "last_comment_by", "last_comment_at", "url", "description"]
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(result["topics"])
        print(f"Wrote CSV to {args.csv}", file=sys.stderr)


if __name__ == "__main__":
    main()