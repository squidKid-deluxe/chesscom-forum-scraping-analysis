# forum_stats_and_scraping

## What this is

A small set of scripts that scrape chess.com club forums, save the results as JSON, and turn those JSON files into PNG charts. The pipeline is:

1. A scraper writes a JSON file (`scrape_forum.py` for topics, `scrape_forum_comments.py` for comments).
2. A viz script reads that JSON and writes a PNG (`forum_charts.py`, `forum_activity.py`, `forum_comments_charts.py`, `forum_comments_activity.py`).
3. `regenerate.sh` runs every viz script against its JSON source and skips missing files with a warning rather than failing.

JSON and PNG files are generated outputs. They are gitignored (see `.gitignore`) and are not committed. Commit the scripts, `regenerate.sh`, `AGENTS.md`, this README, and `.gitignore` only.

## Scrapers

### scrape_forum.py

Crawl every page of a chess.com club forum and collect all topics.

How it works: takes a forum URL or bare slug, walks pages starting at page 1 by following the "Next Page" link, and parses each listing page with `parse_forum.py`. Topics are sorted newest first and written to one JSON file.

Positional argument:
- `club`: forum URL or club slug, e.g. `https://www.chess.com/clubs/forum/improvers` or just `improvers`

Optional arguments:
- `-o, --output PATH`: JSON output path (default: `<slug>.json`)
- `--csv PATH`: also write topics to a CSV file
- `--max-pages N`: stop after N pages (safety cap)
- `--delay SECONDS`: seconds between page requests (default: 0.5)
- `--rememberme VALUE`: CHESSCOM_REMEMBERME seed cookie, or env `CHESS_COM_REMEMBERME`
- `--anonymous`: skip the auth prompt (public clubs only)

Output JSON per topic: title, poster, posted_at, topic, url, comments, description, last_comment_by, last_comment_at.

Example:
```
python scrape_forum.py improvers -o improvers.json
python scrape_forum.py https://www.chess.com/clubs/forum/american-team-of-chess --max-pages 3
```

### scrape_forum_comments.py

Download every comment from a chess.com club forum topic.

How it works: takes a topic URL or bare slug, walks pages oldest-first (page 1 = oldest). Chess.com club forums are append-only, so new comments land on new tail pages. Supports incremental updates: re-running without `--full` loads the existing JSON, fetches only pages with new comments, appends them, re-sorts by comment number, and overwrites the file. Reactions are fetched from chess.com's reactions-service in chunks of up to 20 content ids per request.

Positional argument:
- `topic`: topic URL or slug, e.g. `goal-25-000-comments`

Optional arguments:
- `-o, --output PATH`: JSON output path (default: `<slug>_comments.json`)
- `--csv PATH`: also write comments to a CSV file
- `--max-pages N`: stop after N pages (safety cap)
- `--delay SECONDS`: seconds between page requests (default: 0.5)
- `--rememberme VALUE`: seed cookie, or env `CHESS_COM_REMEMBERME`
- `--anonymous`: skip the auth prompt
- `--full`: ignore any existing output file and re-scrape all pages

Example:
```
python scrape_forum_comments.py goal-25-000-comments -o goal-25-000-comments_comments.json
```

### parse_forum.py

Parse a saved chess.com club forum listing HTML page into structured rows.

How it works: reads an HTML file, extracts one row per topic (title, poster, posted_at, topic, url, comments, description, last comment info). Can emit a compact table to stdout, full JSON, or CSV.

Positional argument:
- `html_file`: path to the saved forum HTML page

Optional arguments:
- `--json`: emit full JSON to stdout
- `--csv PATH`: write rows to a CSV file
- `--limit N`: only parse the first N items
- `--no-description`: drop the description column from CSV/JSON

Example:
```
python parse_forum.py forum_list.html --json
python parse_forum.py forum_list.html --csv out.csv --limit 10
```

## Visualizations

### forum_charts.py

Visualize a forum scrape (topics JSON) into three matplotlib panels on a dark theme, 16:9 at 120 dpi (1920x1080):

1. Histogram: forums created over time (full width, top row)
2. Pie: who creates the most forums (bottom left)
3. Box + whisker: forum sizes for the top creators (bottom right), ranked by total comments, sorted by median

Creator colors come from a stable HSV hue/value grid (8 hues x 3 values = 24 colors), so the same user keeps the same color in the pie and the box plot.

Positional argument:
- `json_file`: path to a `scrape_forum.py` JSON output

Optional arguments:
- `-o, --output PATH`: PNG output path (default: `<club>_charts.png`)
- `--pie-top N`: creators shown individually in the pie before the tail is decomposed (default: 8)
- `--box-top N`: creators in the box plot (default: 15)
- `--min-forums N`: minimum forums for box plot eligibility (default: 5)
- `--bins N`: bar count for the histogram in auto mode (default: 50)
- `--hist-mode {auto,daily,weekly}`: histogram bucketing (default: auto). `auto` uses approx N equal-width buckets; `daily` uses one bar per calendar day including empty days; `weekly` uses one bar per calendar week including empty weeks.
- `--dpi N`: output resolution (default: 120)
- `--pie-max-slices N`: cap on pie legend rows including named creators (default: 20)

Example:
```
python forum_charts.py improvers.json --hist-mode daily
python forum_charts.py american-team-of-chess.json --pie-top 12 --box-top 15 --min-forums 5
```

### forum_activity.py

Plot per-creator forum activity over time. For each creator with at least `--min-forums` forums, draws a line where X is time (one point per day) and Y is the number of forums posted in the preceding rolling window. Uses the same color palette as `forum_charts.py`.

Positional argument:
- `json_file`: path to a `scrape_forum.py` JSON output

Optional arguments:
- `-o, --output PATH`: PNG output path (default: `<club>_activity.png`)
- `--min-forums N`: minimum forums for a creator to appear (default: 5)
- `--max-lines N`: keep only the top N creators by forum count (default: 10; 0 = no cap)
- `--window N`: rolling window in days (default: 7)
- `--supersample N`: linear-interpolation density before smoothing (default: 4)
- `--sma-window N`: centered simple moving average window on the supersampled series (default: 12)
- `--dpi N`: output resolution (default: 120)

Example:
```
python forum_activity.py improvers.json --min-forums 5 --window 7
python forum_activity.py improvers.json --max-lines 0   # no cap
```

### forum_comments_charts.py

Visualize a comment scrape (comments JSON) into three panels on a dark theme, 16:9 at 120 dpi:

1. Line: cumulative comments over time (full width, top row), with a dashed linear projection to a target goal
2. Pie: who writes the most comments (bottom left)
3. Pie: who quotes people most often as a share of their own comments, limited to people with more than `--min-posts` posts (bottom right). Wedge angles are proportional to quote rate, so a rate above 100% is possible when one comment quotes several people.

Positional argument:
- `json_file`: path to a `scrape_forum_comments.py` JSON output

Optional arguments:
- `-o, --output PATH`: PNG output path (default: `<slug>_comment_charts.png`)
- `--pie-top N`: people shown individually in each pie (default: 8)
- `--min-posts N`: only people with more than this many comments appear in the quoted pie (default: 10)
- `--dpi N`: output resolution (default: 120)
- `--target N`: comment goal for the dashed projection (default: 25000)
- `--project-from YYYY-MM-DD`: start date for the projection's trend line (default: last 21 days)
- `--alias OLD=NEW`: treat one account as another person. Repeatable.

Example:
```
python forum_comments_charts.py goal-25-000-comments_comments.json -o 25k.png
python forum_comments_charts.py goal-25-000-comments_comments.json --pie-top 12 --min-posts 25
```

### forum_comments_activity.py

Comments per commenter over a sliding window. For each of the top commenters, draws a line where X is time (one point per hour) and Y is the number of comments written in the preceding window hours, smoothed with a centered moving average over `--sma-hours`. Window counts are exact at every hourly point; the moving average only smooths the drawn line, so short spikes read as bumps instead of needles.

Positional argument:
- `json_file`: path to a `scrape_forum_comments.py` JSON output

Optional arguments:
- `-o, --output PATH`: PNG output path (default: `<slug>_activity.png`)
- `--top N`: number of commenters to draw by total comments (default: 10)
- `--window-hours N`: trailing window length in hours (default: 168 = 7 days)
- `--step-hours N`: hours between evaluation points (default: 1)
- `--sma-hours N`: centered moving average applied to the drawn line in hours (default: 72 = 3 days; 0 = no smoothing)
- `--dpi N`: output resolution (default: 120)
- `--alias OLD=NEW`: treat one account as another person. Repeatable.

Example:
```
python forum_comments_activity.py goal-25-000-comments_comments.json -o 25k_activity.png
python forum_comments_activity.py goal-25-000-comments_comments.json --top 15 --window-hours 48
```

### build_samples.py

Build per-user context samples for the top-10 commenters. Reads `goal-25-000-comments_comments.json`, picks the top 10 commenters by comment count, samples up to 40 posts each, and writes one text file per user into `user_samples/` with +/-5 comment-number neighbors for conversational context. No CLI args; behavior is set by module-level constants (`SAMPLE_PER_USER`, `CONTEXT`, `SEED`).

Example:
```
python build_samples.py
```

### club_online_pct.py

Fetch the percentage of online members for a chess.com club. Takes a club URL or slug, extracts the club UUID, fetches all members via the ClubMemberSearchService API (paginated), and reports the share whose presence status is online or playing.

Positional argument:
- `club_input`: club URL or slug, e.g. `https://www.chess.com/clubs/members/improvers` or just `improvers`

Optional arguments:
- `-m, --max-members N`: max members to fetch (default: all members)
- `--rememberme VALUE`: CHESSCOM_REMEMBERME seed cookie, or env `CHESS_COM_REMEMBERME`
- `--anonymous`: skip the auth prompt and query as a guest (public clubs only)

Example:
```
python club_online_pct.py improvers
python club_online_pct.py https://www.chess.com/clubs/members/cvc-skribbl-hub -m 50
```

## regenerate.sh

`regenerate.sh` runs every JSON-to-PNG viz script in order. Each script is invoked with the JSON it consumes; missing JSONs are skipped with a warning rather than failing the run.

Usage: `./regenerate.sh`

This script must always be updated to include the latest viz scripts. When you add or modify a chart script, add a `run_chart` invocation (with the JSON it consumes and the PNG it writes) before considering the work done.

Charts produced:
- `improvers_charts.png`, `improvers_activity.png` (from `improvers.json`)
- `american-team-of-chess_charts.png`, `american_team_of_chess_activity.png` (from `american-team-of-chess.json`)
- `goal-25-000-comments_comment_charts.png`, `goal-25-000-comments_activity.png` (from `goal-25-000-comments_comments.json`, with aliases)
- `the-biggest-forum-on-chess-com_comment_charts.png`, `the-biggest-forum-on-chess-com_activity.png` (from `the-biggest-forum-on-chess-com_comments.json`)

### Aliases

Two people post from a second account on the 25k thread. `regenerate.sh` folds each alias pair into one name via `--alias` so the pies and activity lines count them once. Current aliases:

- `yvyvyvyvyvyvyvyvyvybybubU` -> `Ububy-fr`
- `Ububy-fr` -> `Ububy-fr`
- `Blogger` -> `Reefier`
- `Reefier` -> `Reefier`

Each `run_chart` line passes the JSON, the output PNG, and any extra args (aliases or `--target`).

## Authentication

The scrapers and `club_online_pct.py` optionally authenticate with a `CHESSCOM_REMEMBERME` cookie for private clubs. They prompt with `getpass` (hidden input, not stored on disk) and mint a session via GET `/`. Non-interactive alternatives: `--rememberme VALUE` or env `CHESS_COM_REMEMBERME`, or `--anonymous` to skip the prompt (public clubs only). The seed cookie is a year-long credential equivalent to the account. Never commit it or paste it into shared logs.

## Output defaults

PNG output defaults are derived from the club or topic name with spaces replaced by underscores and lowercased. JSON output defaults are `<slug>.json` for topics and `<slug>_comments.json` for comments.

## Gitignore

Generated data files are not committed: `*.json`, `*.png`, `*.html`. Also ignored: Python bytecache (`__pycache__/`, `*.pyc`), virtual environments, and the `user_samples/` directory produced by `build_samples.py`.
