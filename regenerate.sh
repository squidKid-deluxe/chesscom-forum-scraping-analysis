#!/usr/bin/env bash
#
# regenerate.sh — regenerate all forum visualizations from their JSON sources.
#
# Runs every json-to-viz script in the project. Each script is invoked with the
# JSON file it consumes; if that file is missing the step is skipped with a
# warning rather than failing the whole run.
#
# Usage:
#     ./regenerate.sh
#
# This script should always be updated to include the latest viz scripts
# (see /workspace/AGENTS.md).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

log() { printf '[regenerate] %s\n' "$*"; }

run_chart() {
    local script="$1" json="$2" output="$3"
    shift 3
    if [[ ! -f "$json" ]]; then
        log "SKIP $script: $json not found"
        return 0
    fi
    log "RUN $script $json $*"
    # Keep "-o" and its value as separate argv entries; joining them makes
    # argparse read the leading space as part of the filename.
    if [[ -n "$output" ]]; then
        python3 "$script" "$json" -o "$output" "$@"
    else
        python3 "$script" "$json" "$@"
    fi
}

# --- forum topic charts (from scrape_forum.py JSON) -------------------------
run_chart forum_charts.py improvers.json improvers_charts.png
run_chart forum_charts.py american-team-of-chess.json american-team-of-chess_charts.png

# --- per-creator topic activity, 7-day rolling (from scrape_forum.py JSON) --
run_chart forum_activity.py improvers.json improvers_activity.png
run_chart forum_activity.py american-team-of-chess.json american_team_of_chess_activity.png

# Two people post from a second account on the 25k thread. Fold each pair into
# one name so the pies and the activity lines count them once.
ALIASES_25K=(
    --alias yvyvyvyvyvyvyvyvyvybybubU=ubub
    --alias Ububybyvyvyvyvyvyvyvyvy=ubub
    --alias OfficiaIBlogger=reef
    --alias ReefRhino26=reef
)

# --- forum comment charts (from scrape_forum_comments.py JSON) --------------
run_chart forum_comments_charts.py goal-25-000-comments_comments.json \
    goal-25-000-comments_comment_charts.png "${ALIASES_25K[@]}"
run_chart forum_comments_charts.py the-biggest-forum-on-chess-com_comments.json \
    the-biggest-forum-on-chess-com_comment_charts.png --target 50000

# --- per-commenter comment activity, 7-day window on an hourly grid ---------
run_chart forum_comments_activity.py goal-25-000-comments_comments.json \
    goal-25-000-comments_activity.png "${ALIASES_25K[@]}"
run_chart forum_comments_activity.py the-biggest-forum-on-chess-com_comments.json \
    the-biggest-forum-on-chess-com_activity.png

log "done"
