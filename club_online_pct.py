#!/usr/bin/env python3
"""
Fetch the percentage of online members for a chess.com club.

Usage:
    python club_online_pct.py cvc-skribbl-hub
    python club_online_pct.py improvers -m 50
    python club_online_pct.py https://www.chess.com/clubs/members/improvers

Authentication for private clubs (follows give_cheers/AUTHENTICATION.md):

    The script prompts for your CHESSCOM_REMEMBERME cookie with getpass (hidden
    input, not echoed, not stored on disk), then uses it to mint a short-lived
    ACCESS_TOKEN via GET /. Nothing is written to a cookie file.

        python club_online_pct.py cvc-skribbl-hub
        CHESSCOM_REMEMBERME cookie: ********   <- paste, no echo

    Non-interactive alternatives:
        --rememberme VALUE   seed cookie (or env CHESS_COM_REMEMBERME)
        --anonymous          skip auth and query as a guest (public clubs only)

Options:
    -m, --max-members N     Max members to fetch (default: fetch all members)
    --rememberme VALUE      CHESSCOM_REMEMBERME seed (or env CHESS_COM_REMEMBERME)
    --anonymous             do not prompt; query without a session

The seed cookie is a year-long credential equivalent to the account. Never
commit it or paste it into shared logs. If exposed, log out of all devices and
change your password on chess.com.
"""

import argparse
import base64
import getpass
import http.cookiejar
import json
import os
import re
import sys
import time

import requests
from tqdm import tqdm

BASE = "https://www.chess.com"
CLUB_PAGE_URL = BASE + "/club/{club_slug}"
MEMBERS_PAGE_URL = BASE + "/clubs/members/{club_slug}"
API_URL = (
    BASE
    + "/service/clubs/chesscom.clubs.v3.ClubMemberSearchService/QueryClubMembers"
)

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
)

BASE_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US",
    "connect-protocol-version": "1",
    "content-type": "application/json",
    "origin": BASE,
    "priority": "u=1, i",
    "sec-ch-ua": '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
    "sec-ch-ua-arch": "x86",
    "sec-ch-ua-bitness": "64",
    "sec-ch-ua-full-version": "155.0.8059.39",
    "sec-ch-ua-full-version-list": (
        '"Google Chrome";v="155.0.8059.39", "Chromium";v="155.0.8059.39", '
        '"Not(A:Brand";v="24.0.0.0"'
    ),
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-model": "",
    "sec-ch-ua-platform": "Linux",
    "sec-ch-ua-platform-version": "",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "user-agent": UA,
}


def jwt_expiry(token: str) -> int:
    """Decode a JWT's middle base64 segment and return its `exp` unix timestamp."""
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))["exp"]


def normalize_rememberme(value: str) -> str | None:
    """Strip whitespace and an optional 'CHESSCOM_REMEMBERME=' prefix."""
    value = value.strip()
    if value.lower().startswith("chesscom_rememberme="):
        value = value.split("=", 1)[1].strip()
    return value or None


def _rememberme_cookie(value: str) -> http.cookiejar.Cookie:
    """Build a CHESSCOM_REMEMBERME cookie for www.chess.com."""
    return http.cookiejar.Cookie(
        version=0,
        name="CHESSCOM_REMEMBERME",
        value=value,
        port=None,
        port_specified=False,
        domain="www.chess.com",
        domain_specified=True,
        domain_initial_dot=False,
        path="/",
        path_specified=True,
        secure=True,
        expires=None,
        discard=True,
        comment=None,
        comment_url=None,
        rest={"HttpOnly": None},
    )


def build_session(rememberme: str | None) -> requests.Session:
    """One session for the whole run, optionally seeded with a remember-me cookie."""
    session = requests.Session()
    session.headers.update(BASE_HEADERS)
    jar = http.cookiejar.CookieJar()
    if rememberme:
        jar.set_cookie(_rememberme_cookie(rememberme))
    session.cookies = jar
    return session


def authenticate(session: requests.Session) -> str:
    """
    GET https://www.chess.com/ carrying CHESSCOM_REMEMBERME to mint a fresh
    ACCESS_TOKEN + PHPSESSID (and reissue CHESSCOM_REMEMBERME) into the session.
    Return the ACCESS_TOKEN.
    """
    session.get(f"{BASE}/", timeout=30).raise_for_status()

    tokens = {c.name: c.value for c in session.cookies if c.domain.endswith("chess.com")}
    if "ACCESS_TOKEN" not in tokens:
        raise RuntimeError(
            "no ACCESS_TOKEN issued - CHESSCOM_REMEMBERME seed is invalid "
            "(log in again in a browser and copy a fresh cookie)"
        )

    # Belt-and-suspenders: the freshly minted token should not already be expired.
    try:
        if jwt_expiry(tokens["ACCESS_TOKEN"]) <= int(time.time()):
            raise RuntimeError("ACCESS_TOKEN expired immediately after mint")
    except (KeyError, IndexError, json.JSONDecodeError):
        pass

    return tokens["ACCESS_TOKEN"]


def extract_club_uuid(club_url: str, session: requests.Session) -> tuple[str, str]:
    """Extract club UUID from the club page. Returns (uuid, slug)."""
    match = re.search(r"/(?:clubs/members|club)/([^/?#]+)", club_url)
    if not match:
        raise ValueError(f"Could not extract club slug from URL: {club_url}")
    slug = match.group(1)

    # Visit club page to extract UUID (cookies now come from the authenticated jar).
    page_url = CLUB_PAGE_URL.format(club_slug=slug)
    resp = session.get(page_url, timeout=30)
    resp.raise_for_status()

    uuid_match = re.search(r'data-club-uuid="([^"]+)"', resp.text)
    if not uuid_match:
        raise ValueError(f"Could not find data-club-uuid in page: {page_url}")

    # Visit members page to establish session context for API calls.
    session.get(MEMBERS_PAGE_URL.format(club_slug=slug), timeout=30)

    return uuid_match.group(1), slug


def fetch_all_members(
    club_uuid: str, slug: str, session: requests.Session, max_members: int | None = None
) -> list[dict]:
    """Fetch club members with pagination, up to max_members (or all if None)."""
    all_members = []
    page_token = None
    pbar = None

    while True:
        if max_members is not None and len(all_members) >= max_members:
            break

        payload = {
            "query": {
                "orderBy": [
                    {
                        "option": "CLUB_MEMBERS_ORDER_BY_OPTION_ALPHABETICAL",
                        "order": "CLUB_MEMBERS_ORDER_ASC",
                    }
                ],
                "query": {
                    "clubUuid": club_uuid,
                    "bannedStatus": "BANNED_STATUS_NOT_BANNED",
                    "closedStatus": "CLOSED_STATUS_NOT_CLOSED",
                },
            },
            "pagination": {},
        }
        if page_token:
            payload["pagination"]["pageToken"] = page_token

        headers = {"referer": MEMBERS_PAGE_URL.format(club_slug=slug)}
        resp = session.post(API_URL, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        members = data.get("members", [])
        all_members.extend(members)

        pagination = data.get("pagination", {})
        page_token = pagination.get("nextPageToken")

        # Initialize the progress bar once we know the total size.
        if pbar is None:
            total_size = pagination.get("totalSize")
            if max_members is None:
                effective_total = total_size
            else:
                effective_total = (
                    min(total_size, max_members) if total_size else max_members
                )
            pbar = tqdm(
                total=effective_total,
                unit="members",
                desc="Fetching members",
                dynamic_ncols=True,
            )
        pbar.update(len(members))

        if not page_token:
            break

    if pbar is not None:
        pbar.close()

    if max_members is not None:
        return all_members[:max_members]
    return all_members


def calculate_online_percentage(members: list[dict]) -> tuple[float, int, int]:
    """Calculate percentage of online members."""
    if not members:
        return 0.0, 0, 0

    online_count = 0
    for member in members:
        presence = member.get("presence", {})
        status = presence.get("status", "")
        if status in ("PRESENCE_STATUS_ONLINE", "PRESENCE_STATUS_PLAYING"):
            online_count += 1

    total = len(members)
    percentage = (online_count / total) * 100
    return percentage, online_count, total


def slug_from_input(club_input: str) -> str:
    """Accept a full URL or just a club slug, return the slug."""
    match = re.search(r"/(?:clubs/members|club)/([^/?#]+)", club_input)
    if match:
        return match.group(1)
    # Treat the whole input as a slug (reject anything with slashes/spaces).
    if "/" in club_input or " " in club_input:
        raise ValueError(
            f"Invalid club input '{club_input}'. "
            "Pass a full URL (https://www.chess.com/clubs/members/<slug>) or just the slug (<slug>)."
        )
    return club_input


def resolve_rememberme(args: argparse.Namespace) -> str | None:
    """Pick the seed from --rememberme, env, or a hidden getpass prompt."""
    value = args.rememberme or os.environ.get("CHESS_COM_REMEMBERME")
    if value:
        return normalize_rememberme(value)

    if args.anonymous:
        return None

    # Interactive: prompt with hidden input. getpass reads from the tty, not stdin,
    # so it still works when stdout is piped.
    if sys.stdin.isatty():
        try:
            entered = getpass.getpass("CHESSCOM_REMEMBERME cookie (blank = anonymous): ")
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return None
        return normalize_rememberme(entered)

    # Non-interactive without a seed: proceed as a guest.
    return None


def main():
    parser = argparse.ArgumentParser(
        description="Fetch percentage of online members for a chess.com club"
    )
    parser.add_argument(
        "club_input",
        help="Club URL or slug (e.g. https://www.chess.com/clubs/members/improvers, or just 'improvers')",
    )
    parser.add_argument(
        "-m",
        "--max-members",
        type=int,
        default=None,
        help="Maximum members to fetch (default: fetch all members)",
    )
    parser.add_argument(
        "--rememberme",
        default=None,
        help="CHESSCOM_REMEMBERME seed cookie (or env CHESS_COM_REMEMBERME)",
    )
    parser.add_argument(
        "--anonymous",
        action="store_true",
        help="Skip the auth prompt and query as a guest (public clubs only)",
    )
    args = parser.parse_args()

    slug = slug_from_input(args.club_input)
    club_url = MEMBERS_PAGE_URL.format(club_slug=slug)

    rememberme = resolve_rememberme(args)
    session = build_session(rememberme)

    try:
        # Mint / refresh session tokens via GET / when a seed is available.
        if rememberme:
            authenticate(session)

        club_uuid, slug = extract_club_uuid(club_url, session)
        print(f"Club UUID: {club_uuid}", file=sys.stderr)

        members = fetch_all_members(club_uuid, slug, session, max_members=args.max_members)
        print(f"Fetched {len(members)} members", file=sys.stderr)

        pct, online, total = calculate_online_percentage(members)
        print(f"{pct:.1f}% ({online}/{total})")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()