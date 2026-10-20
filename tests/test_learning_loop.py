"""Milestone 9 pieces and the Phase 2 flags: defaults, M5 live P(play), monitor math, alerts, freeze, registry."""
import datetime as dt
import importlib
import os

import numpy as np
import pandas as pd
import pytest

from nbaprops import monitor, pplay
from nbaprops.pipeline import projector


def test_flag_defaults_reproduce_main(monkeypatch):
    for k in list(os.environ):
        if k.startswith("NBAPROPS_"):
            monkeypatch.delenv(k)
    from nbaprops import flags
    f = importlib.reload(flags)
    try:
        assert not any([f.TUNED_KH, f.RATES_SHADOW, f.SIM, f.VENUE, f.REPLAY_FIDELITY, f.MONITOR])
        assert f.PPLAY == "placeholder" and f.MINUTES_MODEL == "structural"
        assert f.version_tags() == "" and f.active() == {}
        monkeypatch.setenv("NBAPROPS_TUNED_KH", "on")
        monkeypatch.setenv("NBAPROPS_PPLAY", "m5")
        f = importlib.reload(flags)
        assert f.version_tags() == "+kh-m4+pplay-m5"
    finally:
        for k in ("NBAPROPS_TUNED_KH", "NBAPROPS_PPLAY"):
            monkeypatch.delenv(k, raising=False)
        importlib.reload(flags)


def test_pplay_model_matches_design_and_orders_statuses():
    m = pplay.Model()
    x = pd.DataFrame({"status": pplay.STATUSES, "mpg20": 1, "rtype": "injury", "dbucket": "0", "hbucket": "2-6h"})
    p = m.p(x)
    assert np.all((p > 0) & (p < 1))
    assert p[0] > p[1] > p[2] > p[3] > p[4]                  # Available > Probable > Questionable > Doubtful > Out
    assert p[4] < 0.02


def test_days_listed_chain():
    """Consecutive earlier team games with the same status (as scripts/pplay_model.py); a gap breaks the chain."""
    games = pd.DataFrame({"game_id": ["a", "b", "c"], "game_date": ["2026-11-01", "2026-11-03", "2026-11-05"],
                          "home": ["BOS"] * 3, "away": ["NYK"] * 3})
    rows = pd.DataFrame({"team": ["BOS", "BOS"], "player_key": ["1", "1"], "status": ["Out", "Questionable"],
                         "game_date": ["2026-11-07", "2026-11-07"]})
    prior = pd.DataFrame({"game_id": ["a", "b", "c"], "team": ["BOS"] * 3, "player_key": ["1"] * 3, "status": ["Out"] * 3})
    assert list(pplay.days_listed(rows, prior, games)) == [6.0, 0.0]          # Out since 11-01; status changed
    gap = prior[prior["game_id"] != "c"]                                     # not listed for the last game
    assert list(pplay.days_listed(rows, gap, games)) == [0.0, 0.0]


def test_mpg10_uses_played_games_only():
    df = pd.DataFrame({"player_key": ["1"] * 13, "min": [30.0] * 10 + [0.0, 10.0, np.nan],
                       "played": [True] * 10 + [False, True, False]})
    m = projector.mpg10(df)
    assert np.isnan(m.iloc[0]) and m.iloc[1] == 30.0
    assert m.iloc[11] == 30.0                                # the DNP row does not count
    assert m.iloc[12] == pytest.approx((9 * 30 + 10) / 10)   # last 10 played: nine 30s + the 10


def test_pit_and_crps_match_brute_force():
    rng = np.random.default_rng(5)
    x = rng.poisson(12, 200_000)
    S = np.array([np.mean(x >= k) for k in range(41)])
    lo = int(np.argmax(S < 0.999)); hi = int(np.max(np.flatnonzero(S > 0.001)))
    sf = np.rint(S[lo:hi + 1] * 10000)
    for y in (3, 12, 25):
        pit, crps = monitor.pit_crps(lo, len(sf), sf, y, 0.5)
        F = lambda k: np.mean(x <= k)
        assert pit == pytest.approx(0.5 * (F(y - 1) + F(y)), abs=2e-3)
        brute = sum((F(k) - (y <= k)) ** 2 for k in range(0, 60))
        assert crps == pytest.approx(brute, abs=0.01)


def test_freeze_window():
    cfg = monitor.config()
    start = dt.date.fromisoformat(cfg["season_start"])
    assert monitor.frozen(start, cfg) and monitor.frozen(start + dt.timedelta(days=13), cfg)
    assert not monitor.frozen(start + dt.timedelta(days=14), cfg) and not monitor.frozen(start - dt.timedelta(days=1), cfg)


def test_coverage_alert_and_resolution():
    cfg = monitor.config()
    md = pd.DataFrame([{"game_date": "2026-12-01", "model_version": "structural-v1", "mode": "pretip", "metric": "dist",
                        "segment": "all", "level": "all", "stat": "pts", "n": 1000, "hit50": 500, "hit80": 700,
                        "sum_crps": 3000.0, "sum_err": -50.0}])
    found = monitor.drift_alerts(md, dt.date(2026, 12, 1), "structural-v1", cfg, [])
    kinds = {(a["kind"], a["severity"]) for a in found}
    assert ("cov80", "alert") in kinds                       # 70% is outside 75-85%: spec alert + forced retrain
    rows = monitor.alert_rows(found, pd.DataFrame(), dt.date(2026, 12, 1), dt.datetime(2026, 12, 2))
    assert set(rows["status"]) == {"open"}
    later = monitor.alert_rows([], rows, dt.date(2026, 12, 2), dt.datetime(2026, 12, 3))
    assert set(later["status"]) == {"resolved"} and set(later["resolved_on"]) == {"2026-12-02"}


def test_recal_payload_needs_enough_dates():
    cfg = monitor.config()
    rng = np.random.default_rng(1)
    dates = [f"2026-11-{d:02d}" for d in range(1, 11)]
    dg = pd.DataFrame({"game_date": np.repeat(dates, 300),
                       "pit_raw": [list((rng.random(12) * 10000).astype(int)) for _ in range(3000)]})
    m6 = dg.assign(m6_x10=[[200, 250, 300]] * 3000, act_min=rng.normal(25, 4, 3000))
    assert monitor.recal_payload(dg, m6, cfg) is None        # 10 game dates < 20
    dates = [str(dt.date(2026, 11, 1) + dt.timedelta(days=i)) for i in range(25)]
    dg = pd.DataFrame({"game_date": np.repeat(dates, 100),
                       "pit_raw": [list((rng.random(12) * 10000).astype(int)) for _ in range(2500)]})
    m6 = dg.assign(m6_x10=[[200, 250, 300]] * 2500, act_min=rng.normal(25, 4, 2500))
    pl = monitor.recal_payload(dg, m6, cfg)
    assert pl is not None and pl["window"]["game_dates"] == 25
    for s, mp in pl["maps"].items():
        assert np.all(np.diff(mp) >= 0) and mp[-1] == 1.0
    assert 0.5 < pl["c_lo"] < 2 and 0.5 < pl["c_hi"] < 2


def test_registry_covers_every_model_feature():
    from scripts import feature_registry as fr
    from scripts import learning_common as lc
    assert fr.check(lc.registry()) == []
