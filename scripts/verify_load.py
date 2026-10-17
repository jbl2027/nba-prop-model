"""Check Supabase row counts against data/processed/ and print DB size. Exit 1 on any mismatch.

    python -m scripts.verify_load --seasons 2021-22,2022-23,2023-24,2024-25,2025-26
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from nbaprops import db
from scripts.load_supabase import TABLES

OUT = Path(__file__).resolve().parents[1] / "data" / "processed"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2021-22,2022-23,2023-24,2024-25,2025-26")
    args = ap.parse_args()
    bad = 0
    print(f"{'table':22}{'local':>9}{'supabase':>10}")
    for table, (_, name) in {**TABLES, "players": (None, None)}.items():
        if table == "players":
            local = len(pd.read_parquet(OUT / "players.parquet"))
        else:
            local = sum(len(pd.read_parquet(p)) for s in args.seasons.split(",")
                        if (p := OUT / s / f"{name}.parquet").exists())
        remote = db.count(table)
        bad += local != remote
        print(f"{table:22}{local:>9}{remote:>10}{'' if local == remote else '  MISMATCH'}")
    print("flagged player_games:", db.count("player_games", dq_flag="true"))
    print(f"db size: {db.rpc('db_size') / 1e6:.1f} MB")
    for r in db.rpc("table_sizes"):
        print(f"  {r['table_name']:22}{r['total_bytes'] / 1e6:8.1f} MB")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
