#!/usr/bin/env python3
"""
Visualize a forum scrape produced by scrape_forum.py.

Three matplotlib subplots on a dark theme, 16:9:
    1. Histogram: forums created over time (full width, top row)
    2. Pie: who creates the most forums (bottom left)
    3. Box + whisker: forum sizes for the top 15 creators (bottom right),
       selected by total comments with a minimum forum count, ordered by median

Creator colors come from an HSV hue/value grid (8 hues x 3 values = 24 colors),
so the same user keeps the same color in the pie and the box plot while nearby
slices stay visually distinct.

Histogram modes (--hist-mode):
    auto    approx N equal-width buckets (--bins, default 50)
    daily   one bar per calendar day, including days with no forums.
            Dates are labelled at least once a week (every Monday), with month
            boundaries marked by a rule and a bold label.
    weekly  one bar per calendar week, including weeks with no forums

Usage:
    python forum_charts.py improvers.json
    python forum_charts.py american-team-of-chess.json --hist-mode daily
    python forum_charts.py improvers.json --hist-mode weekly
    python forum_charts.py improvers.json --pie-top 12 --box-top 15 --min-forums 5
"""

import argparse
import json
from collections import defaultdict
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
from matplotlib.colors import hsv_to_rgb
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np

plt.style.use("dark_background")

FG = "#e8e8e8"
MUTED = "#9aa0a6"
GRID = "#3a3d41"


def plain_title(text: str) -> str:
    """Drop astral-plane characters (emoji) from a title.

    Matplotlib's bundled DejaVu Sans has no glyphs above U+FFFF, so a topic
    name like "Goal: 50,000 Comments 🤯" renders a tofu box in the title.
    """
    return "".join(ch for ch in text if ord(ch) <= 0xFFFF).strip()


def month_tick_interval(span_days: float, target_ticks: int = 12) -> int:
    """Month gap between x ticks, so a long span never overlaps its labels."""
    months = max(1.0, span_days / 30.44)
    return max(1, round(months / target_ticks))


def parse_aliases(pairs: list[str] | None) -> dict[str, str]:
    """Turn --alias OLD=NEW arguments into a rename map."""
    aliases = {}
    for pair in pairs or []:
        old, sep, new = pair.partition("=")
        if not sep or not old or not new:
            raise SystemExit(f"--alias expects OLD=NEW, got {pair!r}")
        aliases[old] = new
    return aliases


def apply_aliases(comments: list[dict], aliases: dict[str, str]) -> list[dict]:
    """Rename usernames so accounts belonging to one person count as one.

    A comment carries a username, and each comment it quotes carries its own,
    so both places get rewritten or the pies disagree with the lines.
    """
    if not aliases:
        return comments
    for comment in comments:
        name = comment.get("username")
        if name in aliases:
            comment["username"] = aliases[name]
        for quote in comment.get("quoted") or []:
            quoted_name = quote.get("username")
            if quoted_name in aliases:
                quote["username"] = aliases[quoted_name]
    return comments


def load_topics(path: str) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["topics"], data


def bucket_calendar(
    topics: list[dict], mode: str
) -> tuple[list[datetime], list[int]]:
    """Calendar-aligned buckets covering every day or every week in the span,
    including buckets with no forums. Returns (bucket_start_dates, counts)."""
    dates = [datetime.fromisoformat(t["posted_at"]).date() for t in topics if t.get("posted_at")]
    if not dates:
        return [], []

    mn, mx = min(dates), max(dates)
    if mode == "daily":
        step, start = timedelta(days=1), mn
    else:
        # ISO weeks aligned to Monday so partial weeks at each end stay whole.
        step, start = timedelta(days=7), mn - timedelta(days=mn.weekday())

    n_buckets = (mx - start) // step + 1
    counts = [0] * n_buckets
    for d in dates:
        counts[(d - start) // step] += 1

    return [start + i * step for i in range(n_buckets)], counts


def bucket_by_time(topics: list[dict], target_buckets: int = 50) -> tuple[list[str], list[int]]:
    """Bucket topics into `target_buckets` equal-width time buckets.

    The bucket width in days is derived from the span, so short clubs get
    day-wide buckets and long clubs get week-wide buckets while both land on
    the same bar count. Returns (labels, counts).
    """
    dates = [datetime.fromisoformat(t["posted_at"]) for t in topics if t.get("posted_at")]
    if not dates:
        return [], []

    mn, mx = min(dates), max(dates)
    span_days = (mx - mn).days
    if span_days <= 0:
        return [mx.strftime("%b %d, %Y")], [len(dates)]

    # Never more buckets than there are days, so daily data is not duplicated.
    n = max(1, min(target_buckets, span_days + 1))
    # Continuous time edges -> every bucket has the same width, bar count is exact.
    edges = np.linspace(mn.toordinal(), mx.toordinal() + 1.0, n + 1)

    counts = [0] * n
    for d in dates:
        counts[int(np.searchsorted(edges, d.toordinal(), side="right")) - 1] += 1

    # Label each bucket by the date it starts at.
    width_days = (edges[-1] - edges[0]) / max(n - 1, 1)
    if width_days >= 25:
        fmt = "%b\n%Y"
    elif width_days >= 3:
        fmt = "%b %d"
    else:
        fmt = "%d"

    labels = [
        datetime.fromordinal(int(edges[i])).strftime(fmt).lstrip("0")
        for i in range(n)
    ]

    # With 50 buckets, month-only labels repeat; show the month on the first
    # bucket of each month so the axis still reads as a timeline.
    if width_days < 25:
        seen = set()
        for i in range(n):
            label_date = datetime.fromordinal(int(edges[i]))
            key = (label_date.year, label_date.month)
            if key in seen:
                labels[i] = label_date.strftime("%d").lstrip("0")
            else:
                seen.add(key)
                labels[i] = label_date.strftime("%b %d")

    return labels, counts


def creators_by_count(topics: list[dict]) -> list[tuple[str, int]]:
    counts = defaultdict(int)
    for t in topics:
        poster = t.get("poster") or "unknown"
        counts[poster] += 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def creators_by_engagement(topics: list[dict], metric: str = "total") -> list[tuple[str, float]]:
    """Rank creators by forum engagement. 'total' = sum of comment counts,
    'median' = median comment count. Only topics that carry a comment count
    are considered."""
    sizes = defaultdict(list)
    for t in topics:
        poster = t.get("poster") or "unknown"
        if t.get("comments") is not None:
            sizes[poster].append(int(t["comments"]))

    if metric == "median":
        ranked = [(name, float(np.median(v))) for name, v in sizes.items()]
    else:
        ranked = [(name, float(sum(v))) for name, v in sizes.items()]
    return sorted(ranked, key=lambda kv: (-kv[1], kv[0]))


def creator_stats(topics: list[dict]) -> dict[str, dict]:
    """Per-creator forum count, total comments and the list of forum sizes."""
    stats: dict[str, dict] = defaultdict(
        lambda: {"forums": 0, "total": 0, "sizes": []}
    )
    for t in topics:
        poster = t.get("poster") or "unknown"
        stats[poster]["forums"] += 1
        if t.get("comments") is not None:
            size = int(t["comments"])
            stats[poster]["total"] += size
            stats[poster]["sizes"].append(size)
    return dict(stats)


def engagement_ranking(
    topics: list[dict], min_forums: int, top: int
) -> list[tuple[str, dict]]:
    """Select the `top` creators by total comments, requiring at least
    `min_forums` forums, then order them by median comments."""
    stats = creator_stats(topics)
    eligible = [
        (name, s) for name, s in stats.items() if s["forums"] >= min_forums
    ]

    # Keep only creators that actually have measurable forum sizes.
    eligible = [(n, s) for n, s in eligible if s["sizes"]]

    by_total = sorted(eligible, key=lambda kv: (-kv[1]["total"], kv[0]))[:top]

    return sorted(
        by_total, key=lambda kv: (-float(np.median(kv[1]["sizes"])), kv[0])
    )


def build_color_map(names: list[str], n_hues: int = 8, n_levels: int = 3) -> dict[str, tuple]:
    """A stable color per creator, so the same user keeps the same color across
    every panel.

    The palette is a hue/value grid with wide steps: sweep the hue circle at
    full value, then step value down firmly and sweep again. 8 hues x 3 values
    gives 24 colors with enough separation that neighbouring pie slices never
    read as the same color. A hue only repeats once a big value step separates
    it, instead of drifting into one corner of the wheel.
    """
    if not names:
        return {}

    palette = []
    for level in range(n_levels):
        # Step value down hard across levels: full, mid, clearly darker.
        value = 1.0 - level * (0.62 / max(n_levels - 1, 1))
        for h in range(n_hues):
            palette.append(hsv_to_rgb((h / n_hues, 0.90, value)))

    return {name: palette[i % len(palette)] for i, name in enumerate(names)}


def pie_slices(
    ranked: list[tuple[str, int]], top: int, name_threshold: int = 5,
    max_slices: int = 20,
) -> list[tuple[str, int, str | None]]:
    """Top `top` creators individually, then the long tail grouped by forum
    count, capped at `max_slices` total legend rows.

    A band with a single creator is named directly ("CoachJKane") rather than
    shown as "1 creator with 5 forums". A band with up to `name_threshold`
    creators is named inline. Groups too small to earn their own row are merged
    into one catch-all band.

    Returns (label, forums, color_key) per row; color_key is a creator name to
    draw in that creator's color, or None for a neutral aggregate slice.
    """
    shown = ranked[:top]
    tail = ranked[top:]

    slices: list[tuple[str, int, str | None]] = [
        (f"{name} ({n})", n, name) for name, n in shown
    ]
    if not tail:
        return slices

    bands: dict[int, list[str]] = defaultdict(list)
    for name, count in tail:
        bands[count].append(name)

    # Biggest contributor first, so the rows kept are the most informative.
    ordered = sorted(
        bands.items(), key=lambda kv: (-kv[0] * len(kv[1]), -kv[0])
    )

    # Reserve one row for the catch-all so the total never exceeds max_slices.
    budget = max(0, max_slices - top - 1)
    kept, overflow = ordered[:budget], ordered[budget:]

    for count, names in kept:
        forum_word = "forum" if count == 1 else "forums"
        if len(names) == 1:
            label, color_key = f"{names[0]} ({count})", names[0]
        elif len(names) <= name_threshold:
            label = f"{', '.join(names)} ({count} {forum_word} each, {count * len(names)} total)"
            color_key = None
        else:
            creator_word = "creator" if len(names) == 1 else "creators"
            label = f"{len(names)} {creator_word} with {count} {forum_word} ({count * len(names)})"
            color_key = None
        slices.append((label, count * len(names), color_key))

    if overflow:
        n_creators = sum(len(names) for _, names in overflow)
        total = sum(c * len(names) for c, names in overflow)
        slices.append((f"{n_creators} other creators ({total})", total, None))

    return slices


def build_figure(
    topics: list[dict], meta: dict, pie_top: int, box_top: int,
    min_forums: int, hist_buckets: int, hist_mode: str, title: str,
    dpi: int = 120, pie_max_slices: int = 20,
):
    # 16:9 at dpi 120 -> 1920x1080.
    fig = plt.figure(figsize=(16, 9), dpi=dpi, constrained_layout=True)
    # constrained_layout honors these pads; tight values keep the gutters small.
    fig.get_layout_engine().set(w_pad=0.005, h_pad=0.005, wspace=0.04, hspace=0.06)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.0, 1.35])

    ax_hist = fig.add_subplot(gs[0, :])
    ax_pie = fig.add_subplot(gs[1, 0])
    ax_box = fig.add_subplot(gs[1, 1])

    for ax in (ax_hist, ax_pie, ax_box):
        ax.set_facecolor("#22242800")
        ax.tick_params(colors=MUTED, labelsize=10)
        for sp in ax.spines.values():
            sp.set_color(GRID)
        ax.grid(color=GRID, linewidth=0.7, alpha=0.6)

    # One stable color per creator, shared by the pie and the box plot.
    ranked_by_count = creators_by_count(topics)
    color_map = build_color_map([name for name, _ in ranked_by_count])

    # --- 1. Histogram: forums created over time -----------------------------
    month_starts = []
    if hist_mode == "auto":
        tick_labels, counts = bucket_by_time(topics, hist_buckets)
        x = np.arange(len(tick_labels))
    else:
        bucket_dates, counts = bucket_calendar(topics, hist_mode)
        x = np.arange(len(bucket_dates))
        # Label the date at least once a week: every Monday, plus the first bar.
        # Weekly mode is short enough that this labels nearly every bar.
        tick_labels = [
            d.strftime("%b %d") if (d.weekday() == 0 or i == 0) else ""
            for i, d in enumerate(bucket_dates)
        ]
        month_starts = [
            i for i, d in enumerate(bucket_dates)
            if d.day == 1 and (i == 0 or d.month != bucket_dates[i - 1].month)
        ]

    if len(x):
        colors = plt.cm.viridis(np.linspace(0.35, 0.85, len(x)))
        ax_hist.bar(x, counts, color=colors, edgecolor="#101114", linewidth=0.5)
        ax_hist.set_xticks(x)
        ax_hist.set_xticklabels(tick_labels, rotation=90, ha="center", fontsize=7)
        ax_hist.set_xlim(-0.6, len(x) - 0.4)
        # Vertical rules at month boundaries, so a dense weekly label grid still
        # shows where months change.
        for i in month_starts:
            ax_hist.axvline(i, color="#5a5e63", linewidth=0.6, alpha=0.5, zorder=0)
        if month_starts:
            for tick, i in zip(ax_hist.get_xticklabels(), month_starts):
                if i < len(tick_labels) and tick_labels[i]:
                    tick.set_fontweight("bold")

        mode_note = {"auto": "", "daily": " by day", "weekly": " by week"}[hist_mode]
        ax_hist.set_ylabel("forums created", color=FG, fontsize=12)
        ax_hist.set_title(
            f"Forums created over time{mode_note}", color=FG, fontsize=14, pad=12
        )
        # Per-bar value labels only fit when the bars are wide enough to read.
        if hist_mode == "weekly" or (hist_mode == "auto" and len(x) <= 60):
            for xi, c in zip(x, counts):
                if c:
                    ax_hist.text(xi, c, str(c), ha="center", va="bottom",
                                 color=FG, fontsize=7.5)
        else:
            peak = max(counts)
            for xi, c in zip(x, counts):
                if c == peak:
                    ax_hist.text(xi, c, str(c), ha="center", va="bottom",
                                 color=FG, fontsize=8)

    # --- 2. Pie: who creates the most forums --------------------------------
    # Top creators individually, then the tail decomposed by forum count, with
    # single-creator bands named rather than reported as a count.
    slices = pie_slices(ranked_by_count, pie_top, max_slices=pie_max_slices)
    if slices:
        grey_colors = plt.cm.Greys(np.linspace(0.45, 0.72, 12))
        grey_seen = 0
        slice_colors = []
        for _, _, color_key in slices:
            if color_key:
                slice_colors.append(color_map[color_key])
            else:
                # Neutral grey ramp for aggregate bands, so they never read as users.
                slice_colors.append(grey_colors[grey_seen % 12])
                grey_seen += 1

        wedges, _, autotexts = ax_pie.pie(
            [v for _, v, _ in slices],
            labels=None,
            colors=slice_colors,
            autopct=lambda p: f"{p:.0f}%" if p >= 4 else "",
            startangle=90,
            counterclock=False,
            wedgeprops={"linewidth": 1.2, "edgecolor": "#222428"},
            textprops={"color": FG, "fontsize": 10},
            pctdistance=0.78,
        )
        for at in autotexts:
            at.set_color("#101114")
            at.set_fontweight("bold")
        ax_pie.set_title(
            f"Top {pie_top} forum creators (count of forums)", color=FG,
            fontsize=14, pad=12,
        )
        ax_pie.legend(
            wedges,
            [label for label, _, _ in slices],
            loc="center left",
            bbox_to_anchor=(0.99, 0.5),
            frameon=False,
            fontsize=9,
            labelcolor=FG,
        )

    # --- 3. Box + whisker: forum sizes ranked by engagement -----------------
    # Select the top creators by total comments (min 5 forums), then order the
    # boxes by their median forum size.
    ranking = engagement_ranking(topics, min_forums, box_top)
    sizes = {name: s["sizes"] for name, s in ranking}
    plot_names = [name for name, _ in ranking]
    plot_data = [sizes[n] for n in plot_names]

    if plot_data:
        bp = ax_box.boxplot(
            plot_data,
            tick_labels=[
                f"{n}\n({len(sizes[n])} forums)"
                for n in plot_names
            ],
            patch_artist=True,
            widths=0.6,
            showfliers=True,
            flierprops={"marker": "o", "markersize": 4, "markerfacecolor": MUTED,
                        "markeredgecolor": "none", "alpha": 0.7},
            medianprops={"color": "#ffcc55", "linewidth": 1.8},
            whiskerprops={"color": MUTED},
            capprops={"color": MUTED},
        )
        for patch, name in zip(bp["boxes"], plot_names):
            patch.set_facecolor(color_map[name])
            patch.set_alpha(0.8)
            patch.set_edgecolor(FG)
            patch.set_linewidth(1.0)

        ax_box.set_yscale("symlog", linthresh=10)
        ax_box.set_ylabel("forum size (comment count)", color=FG, fontsize=12)
        ax_box.set_title(
            f"Forum sizes of the top {len(plot_names)} creators "
            f"(min {min_forums} forums)\nby total comments, sorted by median",
            color=FG, fontsize=13, pad=12,
        )
        ax_box.tick_params(axis="x", labelrotation=40, labelsize=8.5)
        for lbl in ax_box.get_xticklabels():
            lbl.set_color(MUTED)
            lbl.set_ha("right")

    fig.suptitle(title, color=FG, fontsize=17, fontweight="bold")
    return fig


def main():
    ap = argparse.ArgumentParser(description="Charts for a forum scrape JSON.")
    ap.add_argument("json_file", help="Path to a scrape_forum.py JSON output")
    ap.add_argument("-o", "--output", default=None, help="PNG output path (default: <club>_charts.png)")
    ap.add_argument("--pie-top", type=int, default=8,
                    help="Creators shown individually in the pie before the tail is decomposed (default: 8)")
    ap.add_argument("--box-top", type=int, default=15, help="Creators in the box plot (default: 15)")
    ap.add_argument("--min-forums", type=int, default=5,
                    help="Minimum forums for box plot eligibility (default: 5)")
    ap.add_argument("--bins", type=int, default=50,
                    help="Bar count for the histogram in auto mode (default: 50)")
    ap.add_argument("--hist-mode", choices=["auto", "daily", "weekly"], default="auto",
                    help="Histogram bucketing: auto (approx N bars), daily (every calendar day), "
                         "or weekly (every calendar week). Empty buckets are kept in daily/weekly. "
                         "(default: auto)")
    ap.add_argument("--dpi", type=int, default=120,
                    help="Output resolution; 120 at 16:9 is 1920x1080 (default: 120)")
    ap.add_argument("--pie-max-slices", type=int, default=20,
                    help="Cap on pie legend rows, including named creators (default: 20)")
    args = ap.parse_args()

    topics, meta = load_topics(args.json_file)
    if not topics:
        print("No topics found in JSON.", flush=True)
        return

    club = meta.get("club") or "club forum"
    title = (
        f"{club} forum - {len(topics)} forums, "
        f"{len({t['poster'] for t in topics})} creators"
    )
    output = args.output or f"{club.replace(' ', '_').lower()}_charts.png"

    fig = build_figure(
        topics, meta, args.pie_top, args.box_top, args.min_forums,
        args.bins, args.hist_mode, title, args.dpi, args.pie_max_slices,
    )
    fig.savefig(output, facecolor=fig.get_facecolor())
    print(f"Wrote {output}", flush=True)


if __name__ == "__main__":
    main()