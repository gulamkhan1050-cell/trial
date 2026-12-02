"""Collect social-media predictions for one NBA game and write them to a CSV plus a short tally.

Usage:
    python run.py Nuggets 76ers            # away team first, home team second
    python run.py DEN PHI --hours 24 --only reddit,bluesky
"""
import argparse
import csv
import os
from collections import Counter
from datetime import datetime

from collectors import ALL
from extract import extract
from teams import find_code


def load_env(path=".env"):
    if os.path.exists(path):
        for line in open(path):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("away")
    ap.add_argument("home")
    ap.add_argument("--hours", type=int, default=36, help="how far back to look")
    ap.add_argument("--only", default="", help="comma list: reddit,bluesky,x,youtube")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    load_env()

    away, home = find_code(args.away), find_code(args.home)
    wanted = [p for p in (args.only.split(",") if args.only else ALL) if p]
    posts = []
    for name in wanted:
        try:
            posts += ALL[name](away, home, args.hours)
        except Exception as e:  # one platform failing never stops the others
            print(f"{name}: failed - {e}")

    rows = []
    for p in posts:
        pred = extract(p.text, away, home)
        if not pred.relevant:
            continue
        rows.append({**p.__dict__, "text": p.text[:500].replace("\n", " "), **pred.as_dict()})
    rows.sort(key=lambda r: -r["engagement"])

    out = args.out or f"picks_{away}_at_{home}_{datetime.now():%Y%m%d_%H%M}.csv"
    cols = ["platform", "source", "author", "side", "market", "line", "total_lean", "total_line",
            "score", "engagement", "created", "url", "notes", "text"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    sides = Counter(r["side"] for r in rows if r["side"])
    totals = Counter(r["total_lean"] for r in rows if r["total_lean"])
    by_platform = Counter(r["platform"] for r in rows)
    print(f"\n{away} @ {home}: {len(rows)} posts with a prediction (of {len(posts)} read)")
    print("  by platform:", dict(by_platform))
    print("  side picks: ", dict(sides))
    print("  totals:     ", dict(totals))
    print(f"  saved to {out}")


if __name__ == "__main__":
    main()
