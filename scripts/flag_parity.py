"""Merge check: phase2 with every flag off must project exactly what main projects.

    python -m scripts.flag_parity [--dates 2024-12-25,2025-03-03,2026-01-15] [--main-dir ../nba-prop-model]
                                  [--main-python PATH] [--out DIR]

For each date, replays the morning and pre-tip runs (--replay --store local: Supabase history is read, nothing is
written there) once with main's code and once with this checkout's code, with every NBAPROPS_* variable removed
from the environment, and compares the projections row for row: every column except run_id (it carries the
start time) must be identical (exact float equality). Exit 1 on any difference. Christmas Day has a noon tip, so
the games-tipped-before-the-as-of path is covered.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATES = ["2024-12-25", "2025-03-03", "2026-01-15"]
MODES = "morning,pretip"


def replay(code: Path, python: str, date: str, out: Path) -> pd.DataFrame:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NBAPROPS_")}
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("GITHUB_SHA", None)          # model_version would carry it
    cmd = [python, "-m", "scripts.daily", "--replay", "--date", date, "--mode", MODES, "--store", "local",
           "--local-dir", str(out)]
    r = subprocess.run(cmd, cwd=code, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"{code.name} {date} failed:\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}")
    p = out / "projections.parquet"
    if not p.exists():
        raise RuntimeError(f"{code.name} {date}: no projections written to {out}")
    return pd.read_parquet(p)


def compare(a: pd.DataFrame, b: pd.DataFrame) -> list[str]:
    key = ["mode", "game_id", "player_key"]
    if len(a) != len(b):
        return [f"row count {len(a)} vs {len(b)}"]
    if not len(a):
        return []
    if set(a.columns) != set(b.columns):
        return [f"columns differ: {sorted(set(a.columns) ^ set(b.columns))}"]
    a = a.drop(columns="run_id").sort_values(key).reset_index(drop=True)
    b = b.drop(columns="run_id").sort_values(key).reset_index(drop=True)[a.columns]
    diffs = []
    for c in a.columns:
        x, y = a[c], b[c]
        same = (x == y) | (x.isna() & y.isna())
        if not same.all():
            i = int((~same).idxmax())
            diffs.append(f"{c}: {int((~same).sum())} rows (e.g. {a.loc[i, 'player_key']} {a.loc[i, 'mode']}: {x[i]!r} vs {y[i]!r})")
    return diffs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", default=",".join(DATES))
    ap.add_argument("--main-dir", default=str(ROOT.parent / "nba-prop-model"))
    ap.add_argument("--main-python", default=None, help="default: <main-dir>/.venv python, else this interpreter")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    main_dir = Path(args.main_dir).resolve()
    venv = main_dir / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    main_py = args.main_python or (str(venv) if venv.exists() else sys.executable)
    out = Path(args.out or tempfile.mkdtemp(prefix="flag_parity_")).resolve()     # main runs from its own folder
    md = ["## Flag parity: phase2 (all flags off) vs main", "",
          f"main: `{main_dir}` · phase2: `{ROOT}` · modes {MODES}", "",
          "| date | rows (main) | rows (phase2) | identical |", "|---|---|---|---|"]
    bad = False
    for d in args.dates.split(","):
        a = replay(main_dir, main_py, d, out / "main" / d)
        b = replay(ROOT, sys.executable, d, out / "phase2" / d)
        diffs = compare(a, b)
        bad |= bool(diffs) or not len(a)
        md.append(f"| {d} | {len(a):,} | {len(b):,} | {'yes' if not diffs and len(a) else 'NO: ' + '; '.join(diffs[:4])} |")
    md += ["", "**PASS: identical projections.**" if not bad else "**FAIL: projections differ (or none produced).**"]
    print("\n".join(md))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
