# forum_stats_and_scraping

Scripts and data for scraping chess.com forum activity and generating per-user
and per-forum activity charts.

## Contents

**Scrapers**
- `scrape_forum.py` — scrape forum topics; writes a JSON of topic data
- `scrape_forum_comments.py` — scrape forum comments; writes a JSON of comment data
- `parse_forum.py` — parse a saved forum HTML page

**Visualizations (JSON → PNG)**
- `forum_charts.py` — topic charts from `scrape_forum.py` JSON
- `forum_activity.py` — per-creator topic activity, 7-day rolling window
- `forum_comments_charts.py` — comment charts from `scrape_forum_comments.py` JSON
- `forum_comments_activity.py` — per-commenter comment activity, sliding window

**Other**
- `build_samples.py` — build per-user context samples for the top-10 commenters
- `club_online_pct.py` — compute club online percentage
- `regenerate.sh` — run every JSON-to-PNG viz script (skips missing JSONs)

## Data

JSON and PNG files are generated outputs and are not committed to git (see
`.gitignore`). Regenerate them with:

```
./regenerate.sh
```

Missing JSON files are skipped with a warning rather than failing the run.
`regenerate.sh` must always be updated to include the latest viz scripts.

## Notes

Two people post from a second account on the 25k thread; `regenerate.sh` folds
each alias pair into one name via `--alias` so the pies and activity lines count
them once.
