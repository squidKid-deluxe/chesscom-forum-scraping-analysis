#!/usr/bin/env python3
"""
Comments per commenter over a sliding window.

For each of the top commenters, draws a line where:
    X = time (one point per hour across the whole scrape)
    Y = number of comments that person wrote in the preceding 7 days,
        smoothed with a centered moving average over --sma-hours

The window count is exact at every hourly point; the moving average only
smooths the drawn line, so short spikes read as bumps instead of needles.

Colors come from the same palette as forum_charts.py, so a commenter keeps
the same color across scripts.

Usage:
    python forum_comments_activity.py goal-25-000-comments_comments.json
    python forum_comments_activity.py goal-25-000-comments_comments.json -o 25k_activity.png
    python forum_comments_activity.py goal-25-000-comments_comments.json --top 15
    python forum_comments_activity.py goal-25-000-comments_comments.json --window-hours 48
    python forum_comments_activity.py goal-25-000-comments_comments.json --sma-hours 0   # raw
"""

import argparse
import bisect
import json
import sys
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import MaxNLocator

from forum_activity import moving_average
from forum_charts import (
    FG,
    GRID,
    MUTED,
    apply_aliases,
    build_color_map,
    month_tick_interval,
    parse_aliases,
    plain_title,
)

plt.style.use("dark_background")


def load_comments(path: str) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("comments", []), data


def count_by_user(comments: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for c in comments:
        name = c.get("username") or "unknown"
        counts[name] = counts.get(name, 0) + 1
    return counts


def hourly_grid(start: datetime, end: datetime) -> list[datetime]:
    """Whole hours from the hour containing `start` to the hour after `end`."""
    t = start.replace(minute=0, second=0, microsecond=0)
    grid = []
    while t <= end:
        grid.append(t)
        t += timedelta(hours=1)
    return grid


def window_counts(sorted_hours: list[float], eval_hours: list[float], window: float) -> list[int]:
    """For each evaluation hour, how many comment times fall in (t - window, t]."""
    out = []
    for t in eval_hours:
        hi = bisect.bisect_right(sorted_hours, t)
        lo = bisect.bisect_right(sorted_hours, t - window)
        out.append(hi - lo)
    return out


def build_series(
    comments: list[dict],
    top: int,
    window_hours: int,
    step_hours: int,
) -> tuple[list[datetime], dict[str, list[int]], dict[str, int]]:
    """Return (x_hours, {commenter: counts}, {commenter: total comments}).

    The top `top` commenters by total comments are kept; ties break by name.
    """
    per_user: dict[str, list[datetime]] = {}
    for c in comments:
        raw = c.get("timestamp")
        if not raw:
            continue
        per_user.setdefault(c.get("username") or "unknown", []).append(
            datetime.fromisoformat(raw)
        )

    if not per_user:
        return [], {}, {}

    ranked = sorted(per_user.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:top]
    all_times = sorted(d for _, dates in per_user.items() for d in dates)
    start, end = all_times[0], all_times[-1]

    # Hourly evaluation points, coarsened when --step-hours is above 1.
    x_hours = hourly_grid(start, end)
    if step_hours > 1:
        x_hours = x_hours[::step_hours]

    eval_hours = [h.timestamp() / 3600 for h in x_hours]
    series = {
        name: window_counts(
            sorted(d.timestamp() / 3600 for d in dates), eval_hours, window_hours
        )
        for name, dates in ranked
    }
    totals = {name: len(dates) for name, dates in ranked}
    return x_hours, series, totals


def main():
    ap = argparse.ArgumentParser(
        description="Per-commenter comment activity over a sliding window."
    )
    ap.add_argument("json_file", help="Path to a scrape_forum_comments.py JSON output")
    ap.add_argument("-o", "--output", default=None,
                    help="PNG output path (default: <slug>_activity.png)")
    ap.add_argument("--top", type=int, default=10,
                    help="Number of commenters to draw, by total comments (default: 10)")
    ap.add_argument("--window-hours", type=int, default=24 * 7,
                    help="Trailing window length in hours (default: 168 = 7 days)")
    ap.add_argument("--step-hours", type=int, default=1,
                    help="Hours between evaluation points (default: 1)")
    ap.add_argument("--sma-hours", type=int, default=72,
                    help="Centered moving average applied to the drawn line, in "
                         "hours (default: 72 = 3 days, matching the effective "
                         "smoothing in forum_activity.py; 0 = no smoothing)")
    ap.add_argument("--dpi", type=int, default=120,
                    help="Output resolution (default: 120)")
    ap.add_argument("--alias", action="append", metavar="OLD=NEW",
                    help="Treat one account as another person, e.g. when someone "
                         "posts from two accounts. Repeatable.")
    args = ap.parse_args()

    comments, meta = load_comments(args.json_file)
    if not comments:
        print("No comments found in JSON.", file=sys.stderr)
        sys.exit(1)

    comments = apply_aliases(comments, parse_aliases(args.alias))

    x_hours, series, totals = build_series(
        comments, args.top, args.window_hours, args.step_hours
    )
    if not series:
        print("No commenters with timestamps in this scrape.", file=sys.stderr)
        sys.exit(1)

    slug = meta.get("slug") or "comments"
    topic = plain_title(meta.get("topic") or "forum topic")
    output = args.output or f"{slug}_activity.png"

    # Rank the whole commenter list so colors match forum_comments_charts.py.
    ranked_all = sorted(count_by_user(comments).items(), key=lambda kv: (-kv[1], kv[0]))
    color_map = build_color_map([name for name, _ in ranked_all])

    # 21:9 like forum_activity.py: a 2-month span of hourly points needs width.
    fig, ax = plt.subplots(figsize=(21, 9), dpi=args.dpi, constrained_layout=True)
    fig.patch.set_facecolor("#181a1c")
    ax.set_facecolor("#22242800")
    ax.tick_params(colors=MUTED, labelsize=11)
    for sp in ax.spines.values():
        sp.set_color(GRID)
    ax.grid(color=GRID, linewidth=0.7, alpha=0.6)

    xnum = np.array([mdates.date2num(h) for h in x_hours])

    # Smoothing window in points: --sma-hours at whatever step we evaluate on.
    sma_points = max(1, round(args.sma_hours / args.step_hours))

    # Highest-volume commenters drawn last so they sit on top.
    smoothed = {}
    order = sorted(series, key=lambda c: -totals[c])
    for name in order:
        y = np.asarray(series[name], dtype=float)
        y = moving_average(y, sma_points)
        smoothed[name] = y
        ax.plot(
            xnum, y,
            color=color_map[name],
            linewidth=1.7,
            alpha=0.9,
            label=f"{name} ({totals[name]:,})",
        )

    ax.xaxis.set_major_locator(
        mdates.MonthLocator(interval=month_tick_interval((x_hours[-1] - x_hours[0]).days))
    )
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    if (x_hours[-1] - x_hours[0]).days <= 200:
        ax.xaxis.set_minor_locator(mdates.DayLocator(interval=7))
    ax.set_xlim(xnum.min(), xnum.max())
    for lbl in ax.get_xticklabels():
        lbl.set_color(MUTED)

    top_count = max(max(v) for v in smoothed.values())
    ax.set_ylim(0, top_count * 1.06 + 1)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    days = args.window_hours // 24
    window_label = (
        f"the last {days} days" if args.window_hours % 24 == 0
        else f"the last {args.window_hours} hours"
    )
    smooth_label = f", {args.sma_hours}h average" if sma_points > 1 else ""
    ax.set_ylabel(f"comments in {window_label}{smooth_label}", color=FG, fontsize=13)
    ax.set_title(
        f"{topic} - top {len(series)} commenters, "
        f"{window_label}{smooth_label}, sliding every {args.step_hours}h",
        color=FG, fontsize=16, fontweight="bold", pad=14,
    )

    leg = ax.legend(
        loc="upper left", frameon=True, fontsize=11, ncol=1,
        facecolor="#222428", edgecolor=GRID, labelcolor=FG,
    )
    leg.get_frame().set_alpha(0.85)

    fig.savefig(output, facecolor=fig.get_facecolor())
    print(f"Wrote {output} ({len(series)} commenters)", file=sys.stderr)


if __name__ == "__main__":
    main()
