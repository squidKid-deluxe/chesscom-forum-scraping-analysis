#!/usr/bin/env python3
"""
Visualize a forum comment scrape produced by scrape_forum_comments.py.

Three matplotlib panels on a dark theme, 16:9:
    1. Line: cumulative comments over time (full width, top row)
    2. Pie: who writes the most comments (bottom left)
    3. Pie: who quotes people most often (bottom right), as a share of their
       own comments, limited to people with more than 10 posts

Panel 3 plots each person's quote rate (quotes they made / comments they
wrote), not their raw quote count. A rate above 100% is possible when one
comment quotes several people. Wedge angles are proportional to those rates,
so the pie shows who quotes most relative to how much they post.

Quote counts come from each comment's `quoted` list, which the scraper builds
from direct fquote blocks only. A quote of a quote therefore never adds a
second count.

Usage:
    python forum_comments_charts.py goal-25-000-comments_comments.json
    python forum_comments_charts.py goal-25-000-comments_comments.json -o 25k.png
    python forum_comments_charts.py goal-25-000-comments_comments.json --pie-top 12
    python forum_comments_charts.py goal-25-000-comments_comments.json --min-posts 25
"""

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import to_rgba
from matplotlib.ticker import FuncFormatter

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

LINE = "#7fd1ff"
FILL = to_rgba(LINE, 0.14)


def load_comments(path: str) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("comments", []), data


def cumulative_series(comments: list[dict]) -> tuple[list[datetime], list[int]]:
    stamps = sorted(
        datetime.fromisoformat(c["timestamp"])
        for c in comments
        if c.get("timestamp")
    )
    return stamps, list(range(1, len(stamps) + 1))


def commenter_counts(comments: list[dict]) -> Counter:
    return Counter(c.get("username") or "unknown" for c in comments)


def quoted_counts(comments: list[dict]) -> Counter:
    counts = Counter()
    for comment in comments:
        for quote in comment.get("quoted", []):
            counts[quote.get("username") or "unknown"] += 1
    return counts


def quoted_rates(
    comments: list[dict], min_posts: int = 10
) -> list[tuple[str, int, int, float]]:
    """People with more than `min_posts` comments, ranked by the share of their
    own comments that quoted someone: (name, quotes_given, posts, rate).

    A rate can exceed 1.0: one comment can quote several people, so a person
    can be quoted more times than they have posts.
    """
    posts = commenter_counts(comments)
    quotes = quoted_counts(comments)

    rows = [
        (name, quotes.get(name, 0), n, quotes.get(name, 0) / n)
        for name, n in posts.items()
        if n > min_posts
    ]
    return sorted(rows, key=lambda r: (-r[3], -r[1], r[0]))


def pie_slices(ranked: list[tuple[str, int]], top: int, noun: str) -> tuple[list[str], list[int], list[str | None]]:
    """Top `top` entries by name, then one aggregate slice for the tail."""
    shown = ranked[:top]
    tail = ranked[top:]

    labels = [f"{name} ({count:,})" for name, count in shown]
    values = [count for _, count in shown]
    keys: list[str | None] = [name for name, _ in shown]

    if tail:
        labels.append(f"Other ({len(tail):,} {noun}, {sum(v for _, v in tail):,})")
        values.append(sum(v for _, v in tail))
        keys.append(None)

    return labels, values, keys


def rate_slices(
    ranked: list[tuple[str, int, int, float]], top: int
) -> tuple[list[str], list[float], list[str | None]]:
    """Top `top` people by rate, then one aggregate slice for the rest.

    The aggregate's rate is the tail's combined quotes over its combined posts,
    which is the meaningful pooled rate for a group.
    """
    shown = [row for row in ranked[:top] if row[1] > 0]
    # Keep zero-quote people in the tail so their posts still count in the
    # pooled rate, but never give them a wedge.
    tail = [row for row in ranked[top:] if row[1] > 0] + [row for row in ranked if row[1] == 0]

    labels = [f"{name} ({quotes:,}/{posts:,})" for name, quotes, posts, rate in shown]
    values = [rate for _, _, _, rate in shown]
    keys: list[str | None] = [name for name, _, _, _ in shown]

    if tail:
        tail_quotes = sum(r[1] for r in tail)
        tail_posts = sum(r[2] for r in tail)
        labels.append(f"Other ({len(tail):,} people, {tail_quotes:,}/{tail_posts:,})")
        values.append(tail_quotes / tail_posts)
        keys.append(None)

    return labels, values, keys


def draw_pie(ax, slices, color_map, title: str, legend_title: str, mode: str = "share"):
    """Draw a pie and return (wedges, labels) so the caller can place a legend
    in its own axes. `mode` is "share" (wedge labels show share of the whole
    pie) or "rate" (wedge labels show the value itself, e.g. a quote rate)."""
    labels, values, keys = slices
    total = sum(values)
    if not values or total <= 0:
        ax.set_axis_off()
        return [], []

    grey_colors = plt.cm.Greys(np.linspace(0.45, 0.72, 12))
    grey_seen = 0
    colors = []
    for key in keys:
        if key is not None:
            colors.append(color_map[key])
        else:
            colors.append(grey_colors[grey_seen % 12])
            grey_seen += 1

    wedges, _ = ax.pie(
        values,
        labels=None,
        colors=colors,
        startangle=90,
        counterclock=False,
        wedgeprops={"linewidth": 1.2, "edgecolor": "#222428"},
    )

    # Put the number inside each wedge: share of the pie, or the raw rate.
    # Thin wedges get no label; the legend still carries the numbers.
    for wedge, value in zip(wedges, values):
        share = value / total
        if share < 0.025:
            continue
        angle = np.deg2rad((wedge.theta1 + wedge.theta2) / 2)
        x, y = 0.78 * np.cos(angle), 0.78 * np.sin(angle)
        text = f"{value:.0%}" if mode == "rate" else f"{share:.0%}"
        ax.text(
            x, y, text, ha="center", va="center", color="#101114",
            fontsize=10, fontweight="bold",
        )

    ax.set_title(title, color=FG, fontsize=14, pad=12)
    return wedges, labels


def draw_legend(ax, wedges, labels, legend_title: str):
    """Put a pie's legend in a dedicated axes, so it never overflows the figure.

    Font size drops as rows are added; constrained layout sizes axes from
    artists it owns, and a legend is not one of them.
    """
    ax.set_axis_off()
    if not wedges:
        return

    rows = len(labels)
    if rows <= 12:
        fontsize = 10
    elif rows <= 16:
        fontsize = 9
    else:
        fontsize = 8

    ax.legend(
        wedges,
        labels,
        loc="center left",
        bbox_to_anchor=(0.0, 0.5),
        frameon=False,
        fontsize=fontsize,
        labelcolor=FG,
        handlelength=1.0,
        handletextpad=0.6,
        labelspacing=0.45,
        title=legend_title,
        title_fontsize=9,
    )


def build_figure(
    comments: list[dict],
    pie_top: int,
    min_posts: int,
    title: str,
    dpi: int = 120,
    target: int = 25000,
    project_from: datetime | None = None,
):
    fig = plt.figure(figsize=(16, 9), dpi=dpi, constrained_layout=True)
    fig.get_layout_engine().set(w_pad=0.005, h_pad=0.005, wspace=0.04, hspace=0.06)
    gs = fig.add_gridspec(
        2, 4,
        height_ratios=[1.0, 1.15],
        width_ratios=[1.0, 1.30, 1.0, 1.30],
    )

    ax_line = fig.add_subplot(gs[0, :])
    ax_comments = fig.add_subplot(gs[1, 0])
    ax_legend_comments = fig.add_subplot(gs[1, 1])
    ax_quoted = fig.add_subplot(gs[1, 2])
    ax_legend_quoted = fig.add_subplot(gs[1, 3])

    for ax in (ax_line, ax_comments, ax_quoted):
        ax.set_facecolor("#22242800")
        ax.tick_params(colors=MUTED, labelsize=10)
        for spine in ax.spines.values():
            spine.set_color(GRID)

    # --- 1. Cumulative comments over time ----------------------------------
    dates, cumulative = cumulative_series(comments)
    if dates:
        ax_line.plot(dates, cumulative, color=LINE, linewidth=1.8, zorder=3)
        ax_line.fill_between(dates, cumulative, color=FILL, zorder=2)

        # Linear projection to `target` from the recent trend, starting at
        # --project-from (default: the last 21 days). Skipped once the thread
        # has already passed the target.
        project_start = project_from or (dates[-1] - timedelta(days=14))
        proj_x = [d for d in dates if d >= project_start]
        proj_y = [c for d, c in zip(dates, cumulative) if d >= project_start]
        proj_date = None
        if len(proj_x) >= 2 and target > cumulative[-1]:
            xn = np.array([(d - dates[0]).total_seconds() / 86400 for d in proj_x])
            slope_per_day, _intercept = np.polyfit(xn, proj_y, 1)
            days_to_target = (target - cumulative[-1]) / slope_per_day
            proj_date = dates[-1] + timedelta(days=days_to_target)
            # Start the dashed line at the beginning of the estimation window so
            # the slope we're projecting from is visible, not just where it lands.
            project_dates = [proj_x[0], proj_date]
            project_values = [proj_y[0], target]
            ax_line.plot(
                project_dates,
                project_values,
                color=LINE,
                linewidth=1.4,
                linestyle="--",
                zorder=2,
                alpha=0.85,
            )

        xmax = proj_date if proj_date else dates[-1]
        ax_line.set_xlim(dates[0], xmax)
        ymax = max(target, cumulative[-1] * 1.06)
        ax_line.set_ylim(0, ymax)
        axis_span_days = (xmax - dates[0]).days
        ax_line.xaxis.set_major_locator(
            mdates.MonthLocator(interval=month_tick_interval(axis_span_days))
        )
        ax_line.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
        if axis_span_days <= 200:
            ax_line.xaxis.set_minor_locator(mdates.DayLocator(interval=14))
        ax_line.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{int(v):,}"))
        ax_line.grid(color=GRID, linewidth=0.7, alpha=0.6, axis="y")

        span_days = max((dates[-1] - dates[0]).days, 1)
        ax_line.set_ylabel("total comments", color=FG, fontsize=12)
        if proj_date:
            label = (
                f"Comments over time (cumulative, "
                f"{len(dates) / span_days:.0f}/day average) — "
                f"{target // 1000}k around {proj_date:%b %d, %Y}"
            )
        else:
            label = f"Comments over time (cumulative, {len(dates) / span_days:.0f}/day average)"
        ax_line.set_title(label, color=FG, fontsize=14, pad=12)

        # Final actual value.
        ax_line.annotate(
            f"{cumulative[-1]:,}",
            (dates[-1], cumulative[-1]),
            xytext=(-8, 10),
            textcoords="offset points",
            ha="right",
            color=FG,
            fontsize=11,
            fontweight="bold",
        )
        # Projected target label.
        if proj_date:
            ax_line.annotate(
                f"{target // 1000}k {proj_date:%b %d}",
                (proj_date, target),
                xytext=(6, -10),
                textcoords="offset points",
                ha="left",
                color=LINE,
                fontsize=10,
                fontweight="bold",
            )

    # --- 2 and 3. Pies -------------------------------------------------------
    by_comments = commenter_counts(comments).most_common()
    rates = quoted_rates(comments, min_posts)

    commenter_slices = pie_slices(by_comments, pie_top, "people")
    rate_labels = rate_slices(rates, pie_top)

    # One stable color per person across both pies.
    names = [key for key in commenter_slices[2] + rate_labels[2] if key]
    color_map = build_color_map(list(dict.fromkeys(names)))

    wedges, labels = draw_pie(
        ax_comments,
        commenter_slices,
        color_map,
        "Top commenters",
        f"{sum(commenter_slices[1]):,} comments",
    )
    draw_legend(ax_legend_comments, wedges, labels, f"{sum(commenter_slices[1]):,} comments")

    wedges, labels = draw_pie(
        ax_quoted,
        rate_labels,
        color_map,
        f"Most quoted (share of own comments, >{min_posts} posts)",
        f"{len(rates)} people with >{min_posts} posts",
        mode="rate",
    )
    draw_legend(
        ax_legend_quoted, wedges, labels,
        f"quotes / posts, >{min_posts} posts",
    )

    fig.suptitle(title, color=FG, fontsize=17, fontweight="bold")
    return fig


def main():
    ap = argparse.ArgumentParser(description="Charts for a forum comment scrape JSON.")
    ap.add_argument("json_file", help="Path to a scrape_forum_comments.py JSON output")
    ap.add_argument("-o", "--output", default=None, help="PNG output path (default: <slug>_comment_charts.png)")
    ap.add_argument("--pie-top", type=int, default=8,
                    help="People shown individually in each pie (default: 8)")
    ap.add_argument("--min-posts", type=int, default=10,
                    help="Only people with more than this many comments appear in the "
                         "quoted pie (default: 10)")
    ap.add_argument("--dpi", type=int, default=120,
                    help="Output resolution; 120 at 16:9 is 1920x1080 (default: 120)")
    ap.add_argument("--target", type=int, default=25000,
                    help="Comment goal for the dashed projection (default: 25000)")
    ap.add_argument("--project-from", default=None, metavar="YYYY-MM-DD",
                    help="Start date for the projection's trend line (default: the "
                         "last 21 days)")
    ap.add_argument("--alias", action="append", metavar="OLD=NEW",
                    help="Treat one account as another person, e.g. when someone "
                         "posts from two accounts. Repeatable.")
    args = ap.parse_args()

    comments, meta = load_comments(args.json_file)
    if not comments:
        print("No comments found in JSON.", flush=True)
        return

    comments = apply_aliases(comments, parse_aliases(args.alias))

    topic = plain_title(meta.get("topic") or "forum topic")
    slug = meta.get("slug") or "comments"
    output = args.output or f"{slug}_comment_charts.png"
    project_from = (
        datetime.strptime(args.project_from, "%Y-%m-%d")
        if args.project_from else None
    )

    stamps = [c["timestamp"] for c in comments if c.get("timestamp")]
    first = datetime.fromisoformat(min(stamps))
    last = datetime.fromisoformat(max(stamps))
    title = (
        f"{topic} | {len(comments):,} comments, "
        f"{first:%b %d, %Y} to {last:%b %d, %Y}"
    )

    fig = build_figure(
        comments, args.pie_top, args.min_posts, title, args.dpi,
        target=args.target, project_from=project_from,
    )
    fig.savefig(output, facecolor=fig.get_facecolor())
    print(f"Wrote {output}", flush=True)


if __name__ == "__main__":
    main()
