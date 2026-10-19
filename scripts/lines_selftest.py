"""Live round trip of the prop-lines store -> label -> archive -> verify -> delete path, on TEST DATA ONLY.

    python -m scripts.lines_selftest

Uses a fake game (game_id TEST_RT_<timestamp>, game date 2001-01-02 = ISO week 2001-W01), a fake player
(nba:TEST) and a separate archive folder (archive/prop_lines_selftest/), so it cannot touch real rows or
real archive files. The prune is restricted to week 2001-W01. Everything it created is removed at the end
(also on failure) and the removal is checked. Exit 1 on any failed check.
"""
from __future__ import annotations

import datetime as dt
import io
import sys

import pandas as pd

from nbaprops import db, lines
from nbaprops.pipeline.store import SupabaseStore

WEEK, DIR = "2001-W01", "prop_lines_selftest"


def main() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    store, bucket = SupabaseStore(), lines.SupabaseBucket()
    now = dt.datetime.now(dt.timezone.utc)
    gid = f"TEST_RT_{now:%Y%m%dT%H%M%S}"
    path = f"{DIR}/{WEEK}.parquet"
    tip = pd.Timestamp("2001-01-03T00:00Z")
    checks: list[tuple[str, bool, str]] = []
    ok = lambda name, cond, info="": checks.append((name, bool(cond), info))

    def snap(minutes_before, over, line=26.5, closing=False):
        t = tip - pd.Timedelta(minutes=minutes_before)
        rows = [{"game_id": gid, "book": b, "market": "pts", "propline_player_id": "nba:TEST", "player_key": None,
                 "line": line if b == "draftkings" else 5.5, "over_price": over if b == "draftkings" else -110,
                 "under_price": -110, "line_type": "main", "suspended": False, "suspended_at": None,
                 "book_changed_at": None, "is_closing": closing, "fetched_at": t.isoformat()}
                for b in ("draftkings", "fanduel")]
        return rows, closing

    try:
        store.upsert("prop_events", pd.DataFrame([{"game_id": gid, "propline_event_id": "TEST", "game_date": "2001-01-02",
                                                   "tip_utc": tip.isoformat(), "home": "TST", "away": "TST",
                                                   "mapped_utc": now.isoformat()}]))
        # store + label through the collector's own classifier, snapshot by snapshot
        stored = pd.DataFrame()
        plan = [snap(600, -110), snap(570, -115), snap(540, -120), snap(510, -120), snap(480, -120, line=27.5),
                snap(20, -125, line=27.5, closing=True)]
        for rows, closing in plan:
            last = lines.last_stored(store, [gid])
            keep = lines.classify(rows, last, closing)
            store.insert("prop_lines", pd.DataFrame(keep))
        stored = store.read("prop_lines", "*", {"game_id": f"eq.{gid}"})
        kinds = stored["change_kind"].value_counts().to_dict()
        ok("store + label", kinds == {"opening": 2, "price": 3, "line": 1, "unchanged": 1}, str(kinds))
        prunable = int(((stored["change_kind"] == "price") & ~stored["is_closing"].astype(bool)).sum())
        ok("prunable rows (price, not closing)", prunable == 2, str(prunable))

        logs = lines.prune(store, bucket, weeks={WEEK}, archive_dir=DIR)
        log = logs[0] if logs else {}
        ok("prune ran for the test week only", len(logs) == 1 and log.get("week") == WEEK, str([l.get("week") for l in logs]))
        ok("archived = in file = deleted", log.get("status") == "ok" and log.get("rows_archived") == log.get("rows_in_file")
           == log.get("rows_deleted") == prunable, str({k: log.get(k) for k in ("status", "rows_archived", "rows_in_file", "rows_deleted")}))
        arch = bucket.get(path)
        f = pd.read_parquet(io.BytesIO(arch)) if arch else pd.DataFrame()
        ok("archive file in Storage", len(f) == prunable and set(f.get("change_kind", [])) == {"price"}
           and (f.get("game_id") == gid).all(), f"{len(f)} rows at archive/{path}")
        left = store.read("prop_lines", "*", {"game_id": f"eq.{gid}"})
        ok("kept rows: openings, line move, closing rows", len(left) == len(stored) - prunable
           and not ((left["change_kind"] == "price") & ~left["is_closing"].astype(bool)).any(),
           str(left["change_kind"].value_counts().to_dict()))
        pr = store.read("prop_prunes", "*", {"week": f"eq.{WEEK}"})
        ok("prune logged in prop_prunes", len(pr) >= 1 and (pr["file_path"] == f"archive/{path}").all(), f"{len(pr)} row(s)")
        again = lines.prune(store, bucket, weeks={WEEK}, archive_dir=DIR)
        ok("second prune finds nothing", again == [], str(again))
    except Exception as e:  # noqa: BLE001 - report, then still clean up
        ok("no exception", False, f"{type(e).__name__}: {e}")
    finally:
        removed = {"prop_lines": db.delete("prop_lines", {"game_id": f"eq.{gid}"}),
                   "prop_events": db.delete("prop_events", {"game_id": f"eq.{gid}"}),
                   "prop_prunes": db.delete("prop_prunes", {"week": f"eq.{WEEK}"})}
        try:
            db.storage_delete(lines.BUCKET, path)
        except RuntimeError as e:
            removed["storage"] = str(e)
        left = {t: db.count(t, _raw={k: v}) for t, (k, v) in
                {"prop_lines": ("game_id", f"eq.{gid}"), "prop_events": ("game_id", f"eq.{gid}"),
                 "prop_prunes": ("week", f"eq.{WEEK}")}.items()}
        ok("cleanup: test rows gone", not any(left.values()), f"deleted {removed}, remaining {left}")
        ok("cleanup: test file gone", db.storage_get(lines.BUCKET, path) is None, f"archive/{path}")
    width = max(len(n) for n, _, _ in checks)
    for name, passed, info in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name:<{width}}  {info}")
    sys.exit(0 if all(p for _, p, _ in checks) else 1)


if __name__ == "__main__":
    main()
