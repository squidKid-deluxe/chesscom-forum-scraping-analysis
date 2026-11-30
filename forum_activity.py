#!/usr/bin/env python3
"""
Plot forum activity over time per creator.

For each creator with at least N forums, draws a line where:
    X = time (one point per day across the whole scrape)
    Y = number of forums that creator posted in the preceding 7-day window

Colors come from the same HSV palette as forum_charts.py, so a creator keeps
the same color across scripts.

Usage:
    python forum_activity.py improvers.json
    python forum_activity.py american-team-of-chess.json -o americans_activity.png
    python forum_activity.py improvers.json --min-forums 5 --window 7
    python forum_activity.py improvers.json --max-lines 0   # no cap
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

from forum_charts import build_color_map, creators_by_count

FG = "#e8e8e8"
MUTED = "#9aa0a6"
GRID = "#3a3d41"


def load_topics(path: str) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["topics"], data


def supersample(orders: list[float], counts: list[int], factor: int) -> tuple[np.ndarray, np.ndarray]:
    """Linear-interpolate the daily series onto a `factor`-times denser grid."""
    x = np.asarray(orders, dtype=float)
    y = np.asarray(counts, dtype=float)
    if len(x) < 2:
        return x, y
    grid = np.linspace(x[0], x[-1], (len(x) - 1) * factor + 1)
    return grid, np.interp(grid, x, y)


def moving_average(vals: np.ndarray, window: int) -> np.ndarray:
    """Centered simple moving average that stays correct at the edges.

    A plain np.convolve(mode='same') pads with zeros, which drags the first and
    last points toward zero; this divides by the number of real samples instead.
    """
    if window <= 1 or len(vals) == 0:
        return vals
    half = window // 2
    csum = np.concatenate(([0.0], np.cumsum(vals)))
    idx = np.arange(len(vals))
    lo = np.clip(idx - half, 0, len(vals))
    hi = np.clip(idx + half + 1, 0, len(vals))
    return (csum[hi] - csum[lo]) / (hi - lo)


def rolling_window_counts(sorted_orders: list[int], eval_orders: list[int], window: int) -> list[int]:
    """For each evaluation ordinal, how many dates fall in (t - window, t]."""
    out = []
    for t in eval_orders:
        hi = bisect.bisect_right(sorted_orders, t)
        lo = bisect.bisect_right(sorted_orders, t - window)
        out.append(hi - lo)
    return out


def build_series(
    topics: list[dict], min_forums: int, window: int, max_lines: int | None = 10
) -> tuple[list[datetime], dict[str, list[int]], dict[str, int]]:
    """Return (x_days, {creator: counts}, {creator: forum_total}).

    Creators need at least `min_forums` forums to qualify, then the top
    `max_lines` by forum count are kept (None keeps them all).
    """
    counts: dict[str, list[datetime]] = {}
    for t in topics:
        poster = t.get("poster") or "unknown"
        raw = t.get("posted_at")
        if not raw:
            continue
        counts.setdefault(poster, []).append(datetime.fromisoformat(raw))

    # Only creators with at least min_forums forums.
    counts = {k: v for k, v in counts.items() if len(v) >= min_forums}
    if not counts:
        return [], {}, {}

    # Keep the most prolific creators so overlapping lines stay readable.
    if max_lines is not None and len(counts) > max_lines:
        counts = dict(
            sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:max_lines]
        )

    all_dates = sorted(d for dates in counts.values() for d in dates)
    start, end = all_dates[0], all_dates[-1]

    # One evaluation point per day across the whole span.
    x_days, t = [], start
    while t <= end:
        x_days.append(t)
        t += timedelta(days=1)

    eval_orders = [d.toordinal() for d in x_days]
    series = {
        creator: rolling_window_counts(sorted(d.toordinal() for d in dates), eval_orders, window)
        for creator, dates in counts.items()
    }
    totals = {creator: len(dates) for creator, dates in counts.items()}
    return x_days, series, totals


def main():
    ap = argparse.ArgumentParser(description="Per-creator forum activity over time.")
    ap.add_argument("json_file", help="Path to a scrape_forum.py JSON output")
    ap.add_argument("-o", "--output", default=None, help="PNG output path (default: <club>_activity.png)")
    ap.add_argument("--min-forums", type=int, default=5,
                    help="Minimum forums for a creator to appear (default: 5)")
    ap.add_argument("--max-lines", type=int, default=10,
                    help="Keep only the top N creators by forum count (default: 10, 0 = no cap)")
    ap.add_argument("--window", type=int, default=7,
                    help="Window in days for the rolling count (default: 7)")
    ap.add_argument("--supersample", type=int, default=4,
                    help="Linear-interpolation density before smoothing (default: 4)")
    ap.add_argument("--sma-window", type=int, default=12,
                    help="Simple moving average window on the supersampled series (default: 12)")
    ap.add_argument("--dpi", type=int, default=120, help="Output resolution (default: 120)")
    args = ap.parse_args()

    supersample_factor = args.supersample
    sma_window = args.sma_window

    topics, meta = load_topics(args.json_file)
    if not topics:
        print("No topics found in JSON.", file=sys.stderr)
        sys.exit(1)

    club = meta.get("club") or "club forum"
    x_days, series, totals = build_series(
        topics, args.min_forums, args.window,
        None if args.max_lines == 0 else args.max_lines,
    )
    if not series:
        print(
            f"No creator has {args.min_forums}+ forums in this scrape; "
            "lower --min-forums.",
            file=sys.stderr,
        )
        sys.exit(1)

    output = args.output or f"{club.replace(' ', '_').lower()}_activity.png"

    ranked = [name for name, _ in creators_by_count(topics)]
    color_map = build_color_map(ranked)

    # 21:9 at dpi 120 -> 2520x1080, wider than 16:9 so the lines get more room.
    fig, ax = plt.subplots(figsize=(21, 9), dpi=args.dpi, constrained_layout=True)
    fig.patch.set_facecolor("#181a1c")
    ax.set_facecolor("#22242800")
    ax.tick_params(colors=MUTED, labelsize=11)
    for sp in ax.spines.values():
        sp.set_color(GRID)
    ax.grid(color=GRID, linewidth=0.7, alpha=0.6)

    xnum = np.array([mdates.date2num(d) for d in x_days])

    # Highest-engagement creators drawn last so they sit on top.
    order = sorted(series, key=lambda c: -totals[c])
    for name in order:
        sx, sy = supersample([float(v) for v in xnum], list(series[name]), factor=supersample_factor)
        sy = moving_average(sy, sma_window)

        ax.plot(
            sx, sy,
            color=color_map[name],
            linewidth=2.0,
            alpha=0.9,
            label=f"{name} ({totals[name]})",
        )

    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.set_xlim(xnum.min(), xnum.max())
    for lbl in ax.get_xticklabels():
        lbl.set_color(MUTED)

    # Counts are integers, so ticks step by 1.
    top = max(max(v) for v in series.values())
    ax.set_ylim(-0.25, top + 0.6)
    ax.set_yticks(range(0, top + 1))
    ax.set_ylabel(f"forums posted in the last {args.window} days", color=FG, fontsize=13)
    ax.set_title(
        f"{club} forum activity - creators with {args.min_forums}+ forums",
        color=FG, fontsize=16, fontweight="bold", pad=14,
    )

    leg = ax.legend(
        loc="upper left", frameon=True, fontsize=11, ncol=1,
        facecolor="#222428", edgecolor=GRID, labelcolor=FG,
    )
    leg.get_frame().set_alpha(0.85)

    fig.savefig(output, facecolor=fig.get_facecolor())
    print(f"Wrote {output} ({len(series)} creators)", file=sys.stderr)


if __name__ == "__main__":
    main()
