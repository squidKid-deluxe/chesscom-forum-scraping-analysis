# AGENTS.md

Project-specific rules for the workspace at /workspace.

## Regeneration script

`regenerate.sh` runs every json-to-visualization script in the project. It must
**always be updated to include the latest viz scripts**. When you add or modify
a chart script, add a `run_chart` invocation to regenerate.sh (with the JSON it
consumes and the PNG it writes) before considering the work done.

Existing viz scripts:
- `forum_charts.py` — topic charts from `scrape_forum.py` JSON
- `forum_activity.py` — per-creator topic activity, rolling window
- `forum_comments_charts.py` — comment charts from `scrape_forum_comments.py` JSON
- `forum_comments_activity.py` — per-commenter comment activity, sliding window

Run with:
    ./regenerate.sh

Missing JSON files are skipped with a warning rather than failing the run.
