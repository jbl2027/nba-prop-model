"""Phase 2 feature flags (environment variables, read once at import). Every flag's default reproduces main's
live behaviour exactly (checked by scripts/flag_parity.py: replays with all flags off vs main's code).

  NBAPROPS_TUNED_KH=on          M4 tuned padding / half-lives (reference/structural_tuned.json)       [Wednesday]
  NBAPROPS_PPLAY=m5             M5 hours-aware P(play) for report-listed players (reference/pplay_runtime.json);
                                default: the 0.93 / 0.55 / 0.08 / 0 placeholder table                  [Wednesday]
  NBAPROPS_MINUTES_MODEL=lgbm   M6 minutes model (champion from Storage); default structural minutes   [weekend]
  NBAPROPS_RATES_SHADOW=on      M7 rates in shadow mode (run_kind shadow, not on the dashboard)
  NBAPROPS_SIM=on               M8 distributions (needs lgbm minutes); stored when sql/008 is applied
  NBAPROPS_VENUE=on             venue id / neutral site on today's scheduled `games` rows (default: null, as main)
  NBAPROPS_REPLAY_FIDELITY=on   replays skip games tipped before the as-of time and add report-only (inactive)
                                players to the box-listing roster (default: main's replay behaviour; the skip is
                                also on whenever NBAPROPS_MINUTES_MODEL=lgbm or NBAPROPS_RATES_SHADOW=on)
  NBAPROPS_MONITOR=on           M9 nightly learning loop after overnight grading (nbaprops/monitor.py)
Tooling only (no effect on stored projections): NBAPROPS_MODEL_DIR (local artifacts), NBAPROPS_DUMP_FEATURES.
"""
from __future__ import annotations

import os


def _on(name: str) -> bool:
    return os.environ.get(name, "off").strip().lower() == "on"


TUNED_KH = _on("NBAPROPS_TUNED_KH")
PPLAY = os.environ.get("NBAPROPS_PPLAY", "placeholder").strip().lower()
MINUTES_MODEL = os.environ.get("NBAPROPS_MINUTES_MODEL", "structural").strip().lower()
RATES_SHADOW = _on("NBAPROPS_RATES_SHADOW")
SIM = _on("NBAPROPS_SIM")
VENUE = _on("NBAPROPS_VENUE")
REPLAY_FIDELITY = _on("NBAPROPS_REPLAY_FIDELITY")
MONITOR = _on("NBAPROPS_MONITOR")

ALL = {"NBAPROPS_TUNED_KH": TUNED_KH, "NBAPROPS_PPLAY": PPLAY, "NBAPROPS_MINUTES_MODEL": MINUTES_MODEL,
       "NBAPROPS_RATES_SHADOW": RATES_SHADOW, "NBAPROPS_SIM": SIM, "NBAPROPS_VENUE": VENUE,
       "NBAPROPS_REPLAY_FIDELITY": REPLAY_FIDELITY, "NBAPROPS_MONITOR": MONITOR}


def version_tags() -> str:
    """Suffix for model_version from the flags that change point projections (M6 adds its artifact version)."""
    return ("+kh-m4" if TUNED_KH else "") + ("+pplay-m5" if PPLAY == "m5" else "")


def active() -> dict:
    """Flags that differ from the default (run summaries)."""
    default = {"NBAPROPS_PPLAY": "placeholder", "NBAPROPS_MINUTES_MODEL": "structural"}
    return {k: v for k, v in ALL.items() if v != default.get(k, False)}
