#!/usr/bin/env python3
"""
Parse a chess.com club forum listing page into structured rows.

Extracts, for every topic on the page:
  - title        : the thread title
  - poster       : who opened the topic
  - posted_at    : when it was posted (full timestamp from the title attribute)
  - topic        : the club/forum the listing belongs to (e.g. "American Team Of Chess")
  - url          : link to the thread
  - comments     : reply count
  - description  : the opening post body (truncated in the table, full in --json)
  - last_comment_by / last_comment_at : most recent reply

Usage:
    python parse_forum.py forum_list.html
    python parse_forum.py forum_list.html --json
    python parse_forum.py forum_list.html --csv out.csv
    python parse_forum.py forum_list.html --limit 5
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime

from bs4 import BeautifulSoup


DATE_FORMATS = (
    "%b %d, %Y, %I:%M:%S %p",  # Nov 2, 2026, 10:26:23 AM
    "%b %d, %Y, %I:%M %p",     # Nov 2, 2026, 10:26 AM
    "%b %d, %Y",               # Nov 2, 2026
)


def parse_dt(value: str) -> str | None:
    """Parse a chess.com date string into ISO 8601, or return None."""
    value = (value or "").strip()
    if not value:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).isoformat()
        except ValueError:
            continue
    return None


def text_of(node) -> str:
    """Collapsed text of a node, or ''."""
    return node.get_text(" ", strip=True) if node else ""


def parse_forum(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")

    # The forum/club this listing belongs to.
    topic = None
    title_tag = soup.find("title")
    if title_tag:
        topic = re.split(r"\s*\|\s*", title_tag.get_text(strip=True))[0]
    canonical = soup.find("link", rel="canonical")
    canonical_url = canonical["href"] if canonical else None

    rows = []
    for item in soup.select("div.clubs-forums-item"):
        # Title + url
        title_a = item.select_one("a.clubs-forums-title")
        title = text_of(title_a)
        url = title_a["href"] if title_a and title_a.has_attr("href") else None

        # Opening post body
        description = text_of(item.select_one("div.clubs-forums-description"))

        # Footer: original poster + post timestamp + comment count
        poster = None
        poster_a = item.select_one("a.clubs-forums-username")
        if poster_a:
            poster = re.sub(r"^by\s+", "", text_of(poster_a))
        if not poster:
            actions = item.select_one("div.clubs-forums-actions")
            if actions and actions.has_attr("data-username"):
                poster = actions["data-username"]

        posted_at = None
        posted_raw = None
        comments = None
        footer_links = item.select("div.clubs-forums-footer a.clubs-forums-link")
        for link in footer_links:
            span = link.find("span", attrs={"title": True})
            if span:
                posted_raw = span["title"]
                posted_at = parse_dt(posted_raw)
            else:
                count = text_of(link)
                if count.isdigit():
                    comments = int(count)

        # Last comment info
        last_by = text_of(item.select_one("span.clubs-forums-info-username")) or None
        last_at = None
        last_raw = None
        last_time = item.select_one("a.clubs-forums-time span[title]")
        if last_time:
            last_raw = last_time["title"]
            last_at = parse_dt(last_raw)

        rows.append(
            {
                "title": title,
                "poster": poster,
                "posted_at": posted_at,
                "posted_raw": posted_raw,
                "topic": topic,
                "url": url,
                "comments": comments,
                "description": description,
                "last_comment_by": last_by,
                "last_comment_at": last_at,
                "last_comment_raw": last_raw,
            }
        )

    return {"topic": topic, "canonical_url": canonical_url, "count": len(rows), "rows": rows}


def print_table(rows: list[dict]) -> None:
    for i, r in enumerate(rows, 1):
        print(f"[{i}] {r['posted_at'] or r['posted_raw'] or '?'}  by {r['poster'] or '?'}")
        print(f"    topic: {r['topic']}")
        print(f"    title: {r['title']}")
        if r["comments"] is not None:
            print(f"    comments: {r['comments']}  last reply by {r['last_comment_by']} at {r['last_comment_at']}")
        print(f"    url: {r['url']}")
        print()


def main():
    ap = argparse.ArgumentParser(description="Parse a chess.com club forum listing page.")
    ap.add_argument("html_file", help="Path to the saved forum HTML page")
    ap.add_argument("--json", action="store_true", help="Emit full JSON")
    ap.add_argument("--csv", metavar="PATH", help="Write rows to a CSV file")
    ap.add_argument("--limit", type=int, default=None, help="Only parse the first N items")
    ap.add_argument("--no-description", action="store_true", help="Drop the description column from CSV/JSON")
    args = ap.parse_args()

    with open(args.html_file, encoding="utf-8") as f:
        html = f.read()

    data = parse_forum(html)
    rows = data["rows"]
    if args.limit is not None:
        rows = rows[: args.limit]

    if args.json:
        if args.no_description:
            for r in rows:
                r.pop("description", None)
        print(json.dumps({"topic": data["topic"], "canonical_url": data["canonical_url"], "count": len(rows), "rows": rows}, indent=2))
        return

    if args.csv:
        fields = ["title", "poster", "posted_at", "topic", "comments",
                  "last_comment_by", "last_comment_at", "url"]
        if not args.no_description:
            fields.append("description")
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        print(f"Wrote {len(rows)} rows to {args.csv}", file=sys.stderr)
        return

    print_table(rows)


if __name__ == "__main__":
    main()