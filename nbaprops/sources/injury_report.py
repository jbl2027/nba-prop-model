"""Official NBA injury report PDFs (ak-static.cms.nba.com), 2021-22 onward.

URL patterns (verified 2026-10-16 by probing):
  * through 2025-12-21: hourly slots   Injury-Report_YYYY-MM-DD_HHAM.pdf    (e.g. _05PM)
  * from    2025-12-22: 15-min slots   Injury-Report_YYYY-MM-DD_HH_MMAM.pdf (e.g. _05_15PM)
A missing slot returns HTTP 403 (not 404).

The slot in the filename is NOT the report timestamp: an "_05PM" file can be stamped 05:30 PM
inside. Always use the timestamp parsed from the PDF header as the report time (ET).
"""
from __future__ import annotations

import datetime as dt
import io
import re
from dataclasses import asdict, dataclass

import pdfplumber

from nbaprops import http

BASE = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_"
QUARTER_HOUR_START = dt.date(2025, 12, 22)

STATUSES = ("Out", "Doubtful", "Questionable", "Probable", "Available")
NOT_SUBMITTED = "NOT YET SUBMITTED"
X_TOL = 1.5  # post-2025 PDFs have ~2pt word gaps; pdfplumber's default (3) glues words together


def report_url(slot: dt.datetime) -> str:
    """URL for the report slot at ET wall-clock time `slot` (naive datetime)."""
    d = slot.date().isoformat()
    hh = slot.strftime("%I")
    ampm = slot.strftime("%p")
    if slot.date() >= QUARTER_HOUR_START:
        return f"{BASE}{d}_{hh}_{slot.minute:02d}{ampm}.pdf"
    return f"{BASE}{d}_{hh}{ampm}.pdf"


def slot_minutes(day: dt.date) -> int:
    return 15 if day >= QUARTER_HOUR_START else 60


def fetch_pdf(url: str) -> bytes | None:
    r = http.get(url)
    if r.status_code == 200 and r.content[:4] == b"%PDF":
        return r.content
    return None


@dataclass
class InjuryRow:
    report_ts: str | None   # ET wall-clock from PDF header, ISO format
    game_date: str | None   # ISO date
    game_time_et: str | None
    matchup: str | None
    team: str | None
    player: str | None      # "Last, First" as printed; None for NOT_YET_SUBMITTED rows
    status: str             # one of STATUSES or "NOT_YET_SUBMITTED"
    reason: str | None


_HDR_RE = re.compile(r"Injury Report:\s*(\d{2}/\d{2}/\d{2})\s+(\d{1,2}:\d{2})\s*(AM|PM)")
_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")
_MATCHUP_RE = re.compile(r"^[A-Z]{2,3}@[A-Z]{2,3}$")
WRAP_GAP = 12.0  # wrapped reason lines sit ~7pt from their row; farther means a page-break spill
_COLS = ["date", "time", "matchup", "team", "player", "status", "reason"]


def _cluster_lines(words: list[dict], tol: float = 2.5) -> list[list[dict]]:
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(l, key=lambda w: w["x0"]) for l in lines]


def _column_edges(header: list[dict]) -> dict[str, float] | None:
    xs: dict[str, list[float]] = {}
    for w in header:
        xs.setdefault(w["text"], []).append(w["x0"])
    try:
        return {
            "date": 0.0,
            "time": xs["Game"][1] - 3,
            "matchup": xs["Matchup"][0] - 3,
            "team": xs["Team"][0] - 3,
            "player": xs["Player"][0] - 3,
            "status": xs["Current"][0] - 3,
            "reason": xs["Reason"][0] - 3,
        }
    except (KeyError, IndexError):
        return None


def parse_pdf(pdf_bytes: bytes) -> list[InjuryRow]:
    """Parse a report into rows using column x-positions from each page's header row.

    Reasons that wrap onto several lines are attached to the vertically nearest status row.
    Game date/time/matchup/team carry forward down the page and across pages.
    """
    rows: list[InjuryRow] = []
    report_ts = None
    edges: dict[str, float] | None = None  # continuation pages have no column header; reuse
    prev_page_last: InjuryRow | None = None
    carry: dict[str, str | None] = {"game_date": None, "game_time_et": None, "matchup": None, "team": None}

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            if report_ts is None:
                m = _HDR_RE.search(page.extract_text(x_tolerance=X_TOL) or "")
                if m:
                    report_ts = dt.datetime.strptime(" ".join(m.groups()), "%m/%d/%y %I:%M %p").isoformat()

            lines = _cluster_lines(page.extract_words(x_tolerance=X_TOL))
            hdr_idx = next((i for i, l in enumerate(lines)
                            if {"Matchup", "Reason"} <= {w["text"] for w in l}), None)
            if hdr_idx is not None:
                edges = _column_edges(lines[hdr_idx]) or edges
                start = hdr_idx + 1
            else:
                start = 0
            if edges is None:
                continue

            def col_of(x: float) -> str:
                c = "date"
                for k in _COLS:
                    if x >= edges[k]:
                        c = k
                return c

            anchors: list[tuple[float, InjuryRow]] = []
            fragments: list[tuple[float, str]] = []
            for line in lines[start:]:
                joined = " ".join(w["text"] for w in line)
                if joined.startswith(("Page ", "Injury Report:")):
                    continue
                parts: dict[str, list[str]] = {k: [] for k in _COLS}
                for w in line:
                    parts[col_of(w["x0"])].append(w["text"])
                cell = {k: " ".join(v) if v else None for k, v in parts.items()}

                if cell["date"] and _DATE_RE.match(cell["date"]):
                    carry["game_date"] = dt.datetime.strptime(cell["date"], "%m/%d/%Y").date().isoformat()
                if cell["time"] and _TIME_RE.match(cell["time"].split()[0]):
                    carry["game_time_et"] = cell["time"].split()[0]
                if cell["matchup"] and _MATCHUP_RE.match(cell["matchup"]):
                    carry["matchup"] = cell["matchup"]

                if NOT_SUBMITTED in joined:
                    team = (cell["team"] or "").replace(NOT_SUBMITTED, "").strip()
                    if not team:  # "NOT YET SUBMITTED" can spill into the player column
                        team = (cell["team"] or "").strip() or carry["team"]
                    carry["team"] = team
                    rows.append(InjuryRow(None, carry["game_date"], carry["game_time_et"],
                                          carry["matchup"], team, None, "NOT_YET_SUBMITTED", None))
                    continue
                if cell["team"]:
                    carry["team"] = cell["team"]
                if cell["status"] in STATUSES and cell["player"]:
                    r = InjuryRow(None, carry["game_date"], carry["game_time_et"], carry["matchup"],
                                  carry["team"], cell["player"], cell["status"], cell["reason"])
                    rows.append(r)
                    anchors.append((line[0]["top"], r))
                elif cell["reason"] and not cell["player"] and not cell["status"]:
                    fragments.append((line[0]["top"], cell["reason"]))

            grouped: dict[int, list[tuple[float, str]]] = {}
            for top, txt in fragments:
                if anchors and top < anchors[0][0] - WRAP_GAP and prev_page_last is not None:
                    # Reason wrapped across the page break: belongs to the previous page's last row.
                    prev_page_last.reason = f"{prev_page_last.reason or ''} {txt}".strip()
                elif anchors:
                    i = min(range(len(anchors)), key=lambda i: abs(anchors[i][0] - top))
                    grouped.setdefault(i, []).append((top, txt))
            for i, frs in grouped.items():
                atop, r = anchors[i]
                pieces = frs + ([(atop, r.reason)] if r.reason else [])
                r.reason = " ".join(t for _, t in sorted(pieces))
            if anchors:
                prev_page_last = anchors[-1][1]

    for r in rows:
        r.report_ts = report_ts
    return rows


def rows_as_dicts(rows: list[InjuryRow]) -> list[dict]:
    return [asdict(r) for r in rows]
