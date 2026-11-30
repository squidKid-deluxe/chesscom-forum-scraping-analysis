#!/usr/bin/env python3
"""
Build per-user context samples for the top-10 commenters.

For each sampled post, include the +/-5 comment-number neighbors so the
reviewing subagent sees conversational context, not an isolated comment.
"""
import json
import random
from pathlib import Path
from collections import defaultdict

JSON_PATH = "goal-25-000-comments_comments.json"
OUT_DIR = Path("user_samples")
SAMPLE_PER_USER = 40
CONTEXT = 5
SEED = 42


def main():
    data = json.load(open(JSON_PATH, encoding="utf-8"))
    comments = data["comments"]

    by_number = {}
    for c in comments:
        if c.get("number") is not None:
            by_number[c["number"]] = c

    counts = defaultdict(int)
    for c in comments:
        if c.get("username"):
            counts[c["username"]] += 1

    top10 = [name for name, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]]
    print("Top 10:", [(n, counts[n]) for n in top10])

    random.seed(SEED)
    OUT_DIR.mkdir(exist_ok=True)

    for name in top10:
        user_comments = [c for c in comments if c.get("username") == name]
        # Sample without replacement; if user has fewer than SAMPLE_PER_USER, take all.
        n_draw = min(SAMPLE_PER_USER, len(user_comments))
        sample = random.sample(user_comments, n_draw)
        sample.sort(key=lambda c: c.get("number") or 0)

        blocks = []
        for target in sample:
            tn = target.get("number")
            context_nums = range(tn - CONTEXT, tn + CONTEXT + 1)
            ctx_posts = []
            for num in context_nums:
                c = by_number.get(num)
                if c is None:
                    ctx_posts.append(f"[comment #{num}: not in scrape]")
                else:
                    tag = "  >>> TARGET <<<" if c.get("number") == tn else ""
                    body = (c.get("content") or "").strip().replace("\n", " | ")
                    quoted = ""
                    if c.get("quoted"):
                        quoted = "  [quotes: " + "; ".join(
                            f"{q.get('username')}: {q.get('text','')[:80]}" for q in c["quoted"]
                        ) + "]"
                    ts = c.get("timestamp_raw") or c.get("timestamp") or "?"
                    ctx_posts.append(
                        f"#{c.get('number')} {c.get('username')} ({ts}){tag}\n"
                        f"    {body}{quoted}"
                    )
            blocks.append("\n".join(ctx_posts))

        out_path = OUT_DIR / f"{name}.txt"
        header = (
            f"USER: {name}\n"
            f"Total comments in scrape: {counts[name]}\n"
            f"Sampled posts (with +/-{CONTEXT} context): {len(sample)}\n"
            f"Date range: {min(c.get('timestamp','') for c in user_comments)} to "
            f"{max(c.get('timestamp','') for c in user_comments)}\n"
            f"{'='*70}\n\n"
        )
        out_path.write_text(header + "\n\n---\n\n".join(blocks) + "\n", encoding="utf-8")
        print(f"Wrote {out_path} ({len(sample)} sampled posts)")


if __name__ == "__main__":
    main()
