"""Branded post cards (HTML -> PNG with headless Chrome). One portrait size, 1080x1350 (4:5), works on IG, X and Reddit.

Colors and fonts match the site: background #090E12, panels #141B21/#212A33, lime #ADE74E, text #ECEFF2,
Barlow Condensed (display), Barlow (body), JetBrains Mono (numbers). No headshots (NBA photo rights): team badge + name.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / "assets" / "brand" / "logo.png"
W, H = 1080, 1350
BREAK_EVEN = 0.5238          # -110
ET = ZoneInfo("America/New_York")
BOOK = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "pinnacle": "Pinnacle",
        "prizepicks": "PrizePicks", "underdog": "Underdog", "fliff": "Fliff",
        "fanatics": "Fanatics", "novig": "Novig", "betrivers": "BetRivers",
        "hardrock": "Hard Rock"}
BOOK_SHORT = {"draftkings": "DK", "fanduel": "FD", "betmgm": "MGM", "pinnacle": "PIN", "prizepicks": "PP",
              "underdog": "UD", "fliff": "FLF", "fanatics": "FAN", "novig": "NOV", "betrivers": "BR",
              "hardrock": "HR"}
TEAM_COLOR = {"ATL": "#E03A3E", "BKN": "#777D84", "BOS": "#007A33", "CHA": "#1D1160", "CHI": "#CE1141",
              "CLE": "#860038", "DAL": "#00538C", "DEN": "#0E2240", "DET": "#C8102E", "GSW": "#1D428A",
              "HOU": "#CE1141", "IND": "#002D62", "LAC": "#C8102E", "LAL": "#552583", "MEM": "#5D76A9",
              "MIA": "#98002E", "MIL": "#00471B", "MIN": "#236192", "NOP": "#0C2340", "NYK": "#F58426",
              "OKC": "#007AC1", "ORL": "#0077C0", "PHI": "#006BB6", "PHX": "#E56020", "POR": "#E03A3E",
              "SAC": "#5A2D81", "SAS": "#8A8D8F", "TOR": "#CE1141", "UTA": "#4B2D82", "WAS": "#002B5C"}

FONTS = ("https://fonts.googleapis.com/css2?family=Barlow:wght@500;600;700&family=Barlow+Condensed:wght@600;700;800"
         "&family=JetBrains+Mono:wght@500;700&display=swap")

BASE_CSS = """
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:%(w)dpx;height:%(h)dpx;background:#090E12;overflow:hidden}
body{font-family:Barlow,sans-serif;color:#ECEFF2;position:relative}
.bg{position:absolute;inset:0;background:radial-gradient(900px 560px at 50%% 0%%,rgba(173,231,78,.13),transparent 60%%),
 radial-gradient(700px 500px at 100%% 100%%,rgba(173,231,78,.06),transparent 60%%),linear-gradient(180deg,#0c1318,#090E12 60%%)}
.grid{position:absolute;inset:0;opacity:.06;background-image:linear-gradient(#ECEFF2 1px,transparent 1px),
 linear-gradient(90deg,#ECEFF2 1px,transparent 1px);background-size:60px 60px;mask-image:linear-gradient(180deg,#000,transparent 55%%)}
.wrap{position:relative;height:100%%;padding:56px 64px 44px;display:flex;flex-direction:column}
.top{display:flex;justify-content:space-between;align-items:center}
.brand{display:flex;align-items:center;gap:16px}
.brand img{height:70px;filter:drop-shadow(0 0 22px rgba(173,231,78,.45))}
.word{font-family:'Barlow Condensed';font-weight:800;font-size:40px;letter-spacing:1px;text-transform:uppercase}
.word span,.lime{color:#ADE74E}
.chip{font-family:'JetBrains Mono';font-weight:700;font-size:22px;letter-spacing:2px;color:#090E12;background:#ADE74E;
 padding:9px 16px;border-radius:8px}
.chip.ghost{background:transparent;color:#ADE74E;border:2px solid #ADE74E}
.panel{background:linear-gradient(180deg,#1a2229,#141b21);border:1px solid #2a343e;border-radius:18px}
.mono{font-family:'JetBrains Mono';font-weight:700}
.muted{color:#9AA4AE}
.label{font-size:19px;color:#9AA4AE;font-weight:600;text-transform:uppercase;letter-spacing:1.6px}
.foot{margin-top:auto;display:flex;justify-content:space-between;align-items:flex-end;padding-top:18px}
.url{font-family:'Barlow Condensed';font-weight:700;font-size:34px}
.fine{font-size:15px;color:#6c7781;text-align:right;line-height:1.4}
"""


def _logo_uri() -> str:
    return "data:image/png;base64," + base64.b64encode(LOGO.read_bytes()).decode()


def _e(s) -> str:
    return html.escape("" if s is None else str(s))


def fmt_price(p) -> str:
    if p is None or p != p:
        return ""
    p = int(round(float(p)))
    return f"+{p}" if p > 0 else str(p)


def fmt_num(x, nd=1) -> str:
    if x is None or x != x:
        return "-"
    return f"{x:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{x:.0f}"


def tip_et(tip_utc: str) -> str:
    t = dt.datetime.fromisoformat(str(tip_utc).replace("Z", "+00:00")).astimezone(ET)
    return t.strftime("%-I:%M %p ET") if os.name != "nt" else t.strftime("%#I:%M %p ET")


def page(body: str, w: int = W, h: int = H) -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8"><link href="{FONTS}" rel="stylesheet">'
            f"<style>{BASE_CSS % {'w': w, 'h': h}}</style></head><body><div class=\"bg\"></div><div class=\"grid\"></div>"
            f'<div class="wrap">{body}</div></body></html>')


def header(tag: str | None, ghost: str | None = None) -> str:
    """Logo + wordmark; optional chips top right (none on the POTD card: no record or "POTD" label there)."""
    g = f'<span class="chip ghost">{_e(ghost)}</span>' if ghost else ""
    t = f'<span class="chip">{_e(tag)}</span>' if tag else ""
    return (f'<div class="top"><div class="brand"><img src="{_logo_uri()}"><div class="word">Prop<span>Predictor</span>'
            f'</div></div><div style="display:flex;gap:12px">{g}{t}</div></div>')


def footer() -> str:
    return ('<div class="foot"><div class="url">theproppredictor<span class="lime">.com</span></div>'
            '<div class="fine">Model projection, not a guarantee.<br>21+ · Gamble responsibly · 1-800-GAMBLER</div></div>')


def bars_svg(vals: list[float], line: float, side: str, opps: list[str], w: int = 906, h: int = 250,
             labels: bool = True) -> str:
    """Last-10 bars against the line: lime = landed on our side, slate = didn't."""
    if not vals:
        return '<div class="muted" style="font-size:22px">No recent games</div>'
    top = max(max(vals), line) * 1.18 or 1
    n, gap = len(vals), 14
    bw = (w - gap * (n - 1)) / n
    base = h - (34 if labels else 4)
    ly = base - line / top * (base - 30)
    parts = []
    opps = list(opps) + [""] * (n - len(opps))
    for i, (v, o) in enumerate(zip(vals, opps)):
        hit = v > line if side == "over" else v < line
        bh = max(v / top * (base - 30), 3)
        x = i * (bw + gap)
        col = "#ADE74E" if hit else "#3a4652"
        parts.append(f'<rect x="{x:.1f}" y="{base - bh:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="6" fill="{col}"/>')
        if labels:
            parts.append(f'<text x="{x + bw / 2:.1f}" y="{base - bh - 9:.1f}" text-anchor="middle" font-family="JetBrains Mono" '
                         f'font-weight="700" font-size="21" fill="#ECEFF2">{fmt_num(v, 0)}</text>'
                         f'<text x="{x + bw / 2:.1f}" y="{h - 6}" text-anchor="middle" font-family="Barlow" font-weight="600" '
                         f'font-size="17" fill="#6c7781">{_e(o)}</text>')
    parts.append(f'<line x1="0" x2="{w}" y1="{ly:.1f}" y2="{ly:.1f}" stroke="#ECEFF2" stroke-width="3" '
                 f'stroke-dasharray="10 8" opacity=".85"/>')
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">{"".join(parts)}</svg>'


def team_badge(team: str, size: int = 116) -> str:
    c = TEAM_COLOR.get(team, "#212A33")
    return (f'<div style="width:{size}px;height:{size}px;border-radius:50%;background:{c};display:flex;align-items:center;'
            f'justify-content:center;border:4px solid #ADE74E;box-shadow:0 0 30px rgba(173,231,78,.25);flex:none">'
            f'<span style="font-family:\'Barlow Condensed\';font-weight:800;font-size:{size * .36:.0f}px">{_e(team)}</span></div>')


def player_card(c: dict, tag: str | None, ghost: str | None = None, note: str | None = None) -> str:
    """One pick: player, pick banner, projection vs line, last-10 bars, minutes and lines across books."""
    stat = c["stat_label"]
    side = c["side"].upper()
    book = c.get("sb_book") or c.get("best_book")
    line = c.get("sb_line") if c.get("sb_book") else c.get("best_line")
    line = line if line is not None else c["line"]
    price = c.get("sb_price") if c.get("sb_book") else c.get("best_price")
    diff = c["projection"] - line
    chips = "".join(
        f'<span class="mono" style="font-size:20px;padding:8px 12px;border-radius:10px;background:#212A33;'
        f'border:1px solid {"#ADE74E" if o["book"] == book else "#2a343e"}">{BOOK_SHORT.get(o["book"], o["book"])} '
        f'{fmt_num(o["line"])} <span class="muted">{fmt_price(o.get("price"))}</span></span>'
        for o in sorted(c.get("offers") or [], key=lambda o: list(BOOK).index(o["book"]) if o["book"] in BOOK else 9)
        if not o.get("suspended"))
    hits = f'{c["l10_hits"]}/{c["l10_n"]} {c["side"]}' if c.get("l10_n") else "-"
    note_html = (f'<div style="margin-top:16px;font-size:23px;line-height:1.35;color:#C5CCD3">'
                 f'<span class="lime" style="font-weight:700">Why: </span>{_e(note)}</div>') if note else ""
    body = f"""
{header(tag, ghost)}
<div style="display:flex;align-items:center;gap:26px;margin-top:40px">
  {team_badge(c["team"])}
  <div><div style="font-family:'Barlow Condensed';font-weight:800;font-size:76px;line-height:.95;text-transform:uppercase">{_e(c["player_name"])}</div>
  <div class="muted" style="font-size:26px;margin-top:8px;font-weight:600">{_e(c["matchup"])} · {_e(tip_et(c["tip_utc"]))}</div></div>
</div>
<div style="margin-top:30px;display:flex;align-items:center;justify-content:space-between;background:#ADE74E;color:#090E12;border-radius:18px;padding:20px 28px">
  <div style="font-family:'Barlow Condensed';font-weight:800;font-size:72px;line-height:1">{side} {fmt_num(line)} {stat}</div>
  <div style="text-align:right;font-weight:700;font-size:24px;line-height:1.25">{_e(BOOK.get(book, book or ""))}<br><span class="mono" style="font-size:30px">{fmt_price(price)}</span></div>
</div>
<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:20px">
  <div class="panel" style="padding:18px 22px"><div class="label">Our projection</div><div class="mono lime" style="font-size:58px">{fmt_num(c["projection"])}</div></div>
  <div class="panel" style="padding:18px 22px"><div class="label">Line</div><div class="mono" style="font-size:58px">{fmt_num(line)}</div></div>
  <div class="panel" style="padding:18px 22px"><div class="label">Difference</div><div class="mono lime" style="font-size:58px">{"+" if diff > 0 else ""}{fmt_num(diff)}</div></div>
</div>
<div class="panel" style="margin-top:20px;padding:20px 22px 14px">
  <div style="display:flex;justify-content:space-between;margin-bottom:10px"><div class="label">Last {c.get("l10_n") or 0} games · {stat} · <span style="color:#ECEFF2">- - line {fmt_num(line)}</span></div>
  <div class="mono lime" style="font-size:22px">{_e(hits)}</div></div>
  {bars_svg(c.get("l10_vals") or [], line, c["side"], c.get("l10_opps") or [])}
</div>
<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:20px">
  <div><div class="label">{_e(c.get("season_avg_label") or "Season avg")}</div><div class="mono" style="font-size:36px">{fmt_num(c.get("season_avg"))}</div></div>
  <div><div class="label">Last 10 avg</div><div class="mono" style="font-size:36px">{fmt_num(c.get("l10_avg"))}</div></div>
  <div><div class="label">Proj min / last 5</div><div class="mono" style="font-size:36px">{fmt_num(c.get("proj_min"), 0)} <span class="muted" style="font-size:26px">/ {fmt_num(c.get("l5_min"), 0)}</span></div></div>
</div>
<div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:18px">{chips}</div>
{note_html}
{footer()}"""
    return page(body)


def parlay_card(legs: list[dict], tag: str, ghost: str | None = None) -> str:
    rows = []
    for c in legs:
        book = c.get("best_book")
        rows.append(f"""
<div class="panel" style="padding:22px 26px;display:flex;align-items:center;gap:22px">
  {team_badge(c["team"], 84)}
  <div style="flex:1"><div style="font-family:'Barlow Condensed';font-weight:800;font-size:44px;text-transform:uppercase;line-height:1">{_e(c["player_name"])}</div>
  <div class="muted" style="font-size:21px;margin-top:6px">{_e(c["matchup"])} · L10 {c["l10_hits"]}/{c["l10_n"]} over · avg {fmt_num(c.get("l10_avg"))}</div>
  <div style="margin-top:12px">{bars_svg(c.get("l10_vals") or [], c["best_line"], "over", [], w=430, h=64, labels=False)}</div></div>
  <div style="text-align:right"><div style="font-family:'Barlow Condensed';font-weight:800;font-size:46px;color:#ADE74E;line-height:1">OVER {fmt_num(c["best_line"])}<br>{c["stat_label"]}</div>
  <div class="muted mono" style="font-size:20px;margin-top:6px">proj {fmt_num(c["projection"])} · {_e(BOOK_SHORT.get(book, book or ""))}</div></div>
</div>""")
    body = f"""
{header(tag, ghost)}
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:96px;line-height:.95;margin-top:44px;text-transform:uppercase">Tonight's<br><span class="lime">model overs</span></div>
<div class="muted" style="font-size:26px;margin-top:14px">{len(legs)} legs, {len(legs)} different games · every projection above the line</div>
<div style="display:flex;flex-direction:column;gap:16px;margin-top:34px">{"".join(rows)}</div>
{footer()}"""
    return page(body)


def alt_parlay_card(p: dict, day_label: str) -> str:
    """Alt-line parlay (nbaprops/content/parlay.py): each leg's lower rung vs the main line, its last-10 hit rate at
    that rung, the leg price; total odds at the one book."""
    rows = []
    for x in p["legs"]:
        rows.append(f"""
<div class="panel" style="padding:18px 24px;display:flex;align-items:center;gap:20px">
  {team_badge(x["team"], 76)}
  <div style="flex:1;min-width:0"><div style="font-family:'Barlow Condensed';font-weight:800;font-size:42px;text-transform:uppercase;line-height:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{_e(x["player_name"])}</div>
  <div class="muted" style="font-size:20px;margin-top:6px">{_e(x["matchup"])} · {_e(tip_et(x["tip_utc"]))}</div>
  <div class="muted" style="font-size:20px;margin-top:4px">Main line <span style="text-decoration:line-through">{fmt_num(x["main_line"])}</span> · proj {fmt_num(x["projection"])} · <span class="lime">{x["hits"]}/{x["n"]} at {x["rung"]}</span> last {x["n"]}</div></div>
  <div style="text-align:right"><div style="font-family:'Barlow Condensed';font-weight:800;font-size:52px;color:#ADE74E;line-height:1">{x["rung"]} {_e(x["stat_label"])}</div>
  <div class="mono" style="font-size:24px;margin-top:6px">{fmt_price(x["price"])}</div></div>
</div>""")
    body = f"""
{header(day_label)}
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:92px;line-height:.95;margin-top:36px;text-transform:uppercase">Alt line <span class="lime">parlay</span></div>
<div class="muted" style="font-size:25px;margin-top:12px">{len(p["legs"])} overs we like, each bumped down to a safer number</div>
<div style="display:flex;flex-direction:column;gap:14px;margin-top:30px">{"".join(rows)}</div>
<div style="margin-top:22px;display:flex;align-items:center;justify-content:space-between;background:#ADE74E;color:#090E12;border-radius:18px;padding:18px 28px">
  <div style="font-family:'Barlow Condensed';font-weight:800;font-size:54px;line-height:1">{len(p["legs"])}-LEG PARLAY</div>
  <div style="text-align:right;font-weight:700;font-size:24px;line-height:1.2">{_e(BOOK.get(p["book"], p["book"]))}<br><span class="mono" style="font-size:40px">{fmt_price(p["odds"])}</span></div>
</div>
{footer()}"""
    return page(body)


def sheet_card(rows: list[dict], day_label: str, streak_only: bool) -> str:
    """Morning cheat sheet: props with a high last-10 hit rate (xposts.sheet_rows) that the model still projects to
    clear tonight."""
    items = []
    for c in rows:
        book = c.get("sb_book") or c.get("best_book")
        line = c.get("sb_line") if c.get("sb_book") else c.get("best_line")
        line = line if line is not None else c["line"]
        items.append(f"""
<div class="panel" style="padding:10px 20px;display:flex;align-items:center;gap:18px">
  {team_badge(c["team"], 56)}
  <div style="flex:1;min-width:0"><div style="font-family:'Barlow Condensed';font-weight:800;font-size:34px;text-transform:uppercase;line-height:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{_e(c["player_name"])}</div>
  <div class="muted" style="font-size:18px;margin-top:3px">{_e(c["matchup"])} · {_e(tip_et(c["tip_utc"]))}</div></div>
  <div style="font-family:'Barlow Condensed';font-weight:800;font-size:36px;color:#ADE74E;width:250px;text-align:right">{c["side"].upper()} {fmt_num(line)} {c["stat_label"]}</div>
  <div class="mono" style="font-size:26px;width:92px;text-align:right">{c["l10_hits"]}/{c["l10_n"]}</div>
  <div style="width:120px;text-align:right"><div class="mono lime" style="font-size:24px">{fmt_num(c["projection"])}</div>
  <div class="muted" style="font-size:16px">{_e(BOOK_SHORT.get(book, book or ""))}</div></div>
</div>""")
    sub = ("Hit in 8+ of the last 10, and our model projects it again tonight" if streak_only else
           "Hit in 7+ of the last 10, and our model projects it again tonight")
    body = f"""
{header(day_label)}
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:92px;line-height:.95;margin-top:34px;text-transform:uppercase">Model <span class="lime">cheat sheet</span></div>
<div class="muted" style="font-size:24px;margin-top:10px">{sub}</div>
<div style="display:flex;justify-content:flex-end;gap:0;margin-top:22px;padding:0 20px" class="label">
  <span style="width:92px;text-align:right">Last 10</span><span style="width:120px;text-align:right">Proj</span></div>
<div style="display:flex;flex-direction:column;gap:10px;margin-top:8px">{"".join(items)}</div>
{footer()}"""
    return page(body)


def results_card(day_label: str, potd: dict | None, potd_record: dict, props: dict, site: dict | None,
                 season: dict | None = None) -> str:
    """Yesterday's results: POTD, highlighted picks, all flagged picks (site record)."""
    def stat(label, value, color="#ECEFF2", size=64):
        return (f'<div class="panel" style="padding:20px 24px"><div class="label">{label}</div>'
                f'<div class="mono" style="font-size:{size}px;color:{color}">{value}</div></div>')
    u = lambda x: f'{"+" if x > 0 else ""}{x:.1f}u'
    if potd:
        res = potd["result"].upper()
        col = {"WIN": "#4FCE74", "LOSS": "#FC4F4E"}.get(res, "#9AA4AE")
        potd_html = f"""
<div class="panel" style="margin-top:34px;padding:24px 28px;border-color:{col}">
  <div style="display:flex;justify-content:space-between;align-items:center"><div class="label">Pick of the day</div>
  <span class="mono" style="font-size:26px;color:#090E12;background:{col};padding:6px 14px;border-radius:8px">{res}</span></div>
  <div style="font-family:'Barlow Condensed';font-weight:800;font-size:54px;text-transform:uppercase;margin-top:10px">{_e(potd["player_name"])} {potd["side"][0].upper()} {fmt_num(potd["line"])} {potd["stat_label"]}</div>
  <div class="muted" style="font-size:25px">Final: <span class="mono" style="color:#ECEFF2">{fmt_num(potd.get("actual"), 0)}</span> · projection {fmt_num(potd["projection"])}</div>
</div>"""
    else:
        potd_html = ""
    rec = potd_record
    potd_rec_html = props_html = ""
    if rec["wins"] + rec["losses"] + rec["pushes"]:
        potd_rec_html = f"""
<div class="label" style="margin-top:30px">Pick of the day record</div>
<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:12px">
 {stat("W-L", f'{rec["wins"]}-{rec["losses"]}' + (f'-{rec["pushes"]}' if rec["pushes"] else ""), size=46)}{stat("Units", u(rec["units"]), "#ADE74E" if rec["units"] >= 0 else "#FC4F4E", 46)}{stat("Streak", rec["streak"] or "-", size=46)}
</div>"""
    if props["wins"] + props["losses"] + props["pushes"]:
        props_html = f"""
<div class="label" style="margin-top:30px">Highlighted picks · last night</div>
<div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:12px">
 {stat("Record", f'{props["wins"]}-{props["losses"]}' + (f'-{props["pushes"]}' if props["pushes"] else ""), size=46)}{stat("Units", u(props["units"]), "#ADE74E" if props["units"] >= 0 else "#FC4F4E", 46)}
</div>"""
    site_html = ""
    if site and site.get("picks"):
        site_html = f"""
<div class="label" style="margin-top:30px">Every morning edge · {_e(site["label"])} · {site["picks"]:,} picks graded at the morning line</div>
<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:12px">
 {stat("Record", f'{site["wins"]}-{site["losses"]}', size=46)}{stat("Hit rate", f'{site["hit_rate"] * 100:.1f}%', "#ADE74E" if site["hit_rate"] >= BREAK_EVEN else "#FC4F4E", 46)}{stat("Units", u(site["units"]), "#ADE74E" if site["units"] >= 0 else "#FC4F4E", 46)}
</div>
"""
    if season and season.get("picks") and not (potd and props["wins"] + props["losses"] + props["pushes"]):
        # full card (POTD + its record + highlighted picks + last night) has no room left: season goes to the weekly
        clv = (f'{stat("Lines moved our way", f"{season["clv_beat"] * 100:.0f}%", "#ADE74E", 46)}'
               if season.get("clv_beat") is not None else "")
        site_html += f"""
<div class="label" style="margin-top:30px">{season.get("card_label", "Season so far")} · {season["picks"]:,} picks graded</div>
<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:12px">
 {stat("Record", f'{season["wins"]}-{season["losses"]}', size=46)}{stat("Hit rate", f'{season["hit_rate"] * 100:.1f}%', "#ADE74E" if season["hit_rate"] >= BREAK_EVEN else "#FC4F4E", 46)}{stat("Units", u(season["units"]), "#ADE74E" if season["units"] >= 0 else "#FC4F4E", 46)}
</div>
""" + ("" if potd else f"""
<div style="display:grid;grid-template-columns:1fr 2fr;gap:16px;margin-top:16px">{clv}
 <div class="panel" style="padding:20px 24px;display:flex;align-items:center;font-size:23px;line-height:1.35;color:#C5CCD3">Break-even at -110 is 52.4%. Every result is public, losses included.</div></div>""")
    else:
        site_html += '<div class="muted" style="font-size:21px;margin-top:14px">Break-even at -110 is 52.4%. Every result is public, losses included.</div>'
    body = f"""
{header("RESULTS", day_label)}
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:100px;line-height:.95;margin-top:40px;text-transform:uppercase">Last night's<br><span class="lime">receipts</span></div>
{potd_html}
{potd_rec_html}
{props_html}
{site_html}
{footer()}"""
    return page(body)


def weekly_card(week_label: str, days: list[dict], wk: dict, props: dict, site7: dict | None, alltime: dict,
                show_potd: bool = True, season: dict | None = None) -> str:
    """Monday recap: one tile per day (POTD result), the week's POTD and highlighted-pick records, all flagged edges.
    show_potd=False (POTD stopped 2026-11-01) leaves the POTD row and records out."""
    def stat(label, value, color="#ECEFF2", size=46):
        return (f'<div class="panel" style="padding:20px 24px"><div class="label">{label}</div>'
                f'<div class="mono" style="font-size:{size}px;color:{color}">{value}</div></div>')

    def u(x):
        return f'{"+" if x > 0 else ""}{x:.1f}u'

    def wl(r):
        return f'{r["wins"]}-{r["losses"]}' + (f'-{r["pushes"]}' if r["pushes"] else "")

    col = {"win": "#4FCE74", "loss": "#FC4F4E", "push": "#9AA4AE", "void": "#9AA4AE"}
    tiles = []
    for d in days:
        r = d.get("result")
        mark = {"win": "W", "loss": "L", "push": "P", "void": "V"}.get(r, "-")
        bg = col.get(r, "#212A33")
        sub = _e(d["player_name"].split()[-1]) if d.get("player_name") else "no pick"
        fg = "#090E12" if r else "#6c7781"
        tiles.append(f'<div style="flex:1;text-align:center"><div class="label" style="font-size:17px">{d["dow"]}</div>'
                     f'<div class="mono" style="margin-top:8px;height:96px;border-radius:14px;background:{bg};display:flex;'
                     f'align-items:center;justify-content:center;font-size:44px;color:{fg}">{mark}</div>'
                     f'<div class="muted" style="font-size:16px;margin-top:8px">{sub}</div></div>')
    props_html = ""
    if props["wins"] + props["losses"] + props["pushes"]:
        pc = "#ADE74E" if props["units"] >= 0 else "#FC4F4E"
        props_html = (f'<div class="label" style="margin-top:28px">Highlighted picks · this week</div>'
                      f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:12px">'
                      f'{stat("Record", wl(props))}{stat("Units", u(props["units"]), pc)}</div>')
    site_html = ""
    if site7 and site7.get("picks"):
        sc = "#ADE74E" if site7["units"] >= 0 else "#FC4F4E"
        rec7 = f'{site7["wins"]}-{site7["losses"]}'
        hit7 = f'{site7["hit_rate"] * 100:.1f}%'
        site_html = (f'<div class="label" style="margin-top:28px">{site7.get("label", "Every morning edge · last 7 days")} · {site7["picks"]:,} picks</div>'
                     f'<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:12px">'
                     f'{stat("Record", rec7)}{stat("Hit rate", hit7, "#ADE74E" if site7["hit_rate"] >= BREAK_EVEN else "#FC4F4E")}{stat("Units", u(site7["units"]), sc)}</div>')
    # without the POTD (2026-11-02, user): no highlighted-picks block; closing line value and the season instead
    if not show_potd and site7 and site7.get("clv_props"):
        beat = site7["clv_beat"]
        site_html += (f'<div class="label" style="margin-top:28px">Beat the closing line · last 7 days · '
                      f'{site7["clv_props"]:,} props</div>'
                      f'<div class="panel" style="margin-top:12px;padding:22px 26px;display:flex;align-items:center;gap:26px">'
                      f'<div class="mono" style="font-size:72px;color:{"#ADE74E" if beat >= 0.5 else "#FC4F4E"}">'
                      f'{beat * 100:.1f}%</div><div class="muted" style="font-size:23px;line-height:1.35">of our '
                      f'edges got a better number than the line at tip.<br>The best long-run sign of a real edge.</div></div>')
    if not show_potd and season and season.get("picks"):
        sc2 = "#ADE74E" if season["units"] >= 0 else "#FC4F4E"
        hc2 = "#ADE74E" if season["hit_rate"] >= BREAK_EVEN else "#FC4F4E"
        rec_s = str(season["wins"]) + "-" + str(season["losses"])
        hit_s = "{:.1f}%".format(season["hit_rate"] * 100)
        site_html += (f'<div class="label" style="margin-top:28px">{season.get("card_label", "Season · every morning edge")} · {season["picks"]:,} picks</div>'
                      f'<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:12px">'
                      f'{stat("Record", rec_s)}{stat("Hit rate", hit_s, hc2)}{stat("Units", u(season["units"]), sc2)}</div>')
    wc = "#ADE74E" if wk["units"] >= 0 else "#FC4F4E"
    potd_html = (f'<div class="label" style="margin-top:30px">Pick of the day · every day</div>'
                 f'<div style="display:flex;gap:12px;margin-top:12px">{"".join(tiles)}</div>'
                 f'<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:22px">'
                 f'{stat("Week", wl(wk))}{stat("Week units", u(wk["units"]), wc)}{stat("All-time", wl(alltime))}</div>')
    body = f"""
{header("WEEKLY", week_label)}
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:96px;line-height:.95;margin-top:40px;text-transform:uppercase">This week's<br><span class="lime">receipts</span></div>
{potd_html if show_potd else ""}
{props_html if show_potd else ""}
{site_html}
{footer()}"""
    return page(body)


_LIST_STATS = [(r"\bassists?\b|\bdimes\b", "assists"), (r"\b3pm\b|\bthrees\b|\b3-pointers?\b|\bthree-pointers?\b", "3PM"),
               (r"\brebounds?\b|\bboards\b", "rebounds"), (r"\bpra\b|\bpts\s*\+\s*reb\s*\+\s*ast\b", "PRA"),
               (r"\bpoints\b|\bscoring\b", "points"), (r"\bsteals?\b", "steals"), (r"\bblocks?\b", "blocks")]
_NAME_W = r"(?:Jr\.|Sr\.|[A-Z]\.|[A-Z][\w'\-]+)"
_LIST_ROW = re.compile(rf"({_NAME_W}(?: {_NAME_W}){{0,2}})(?: at| is at|:)? (\d{{1,2}}(?:\.\d)?)\b(?!\s*(?:%|u\b|-\d))")
_NOT_NAMES = {"Our", "Tonight", "Top", "The", "Each", "These", "Projections", "Record", "Season", "Last", "Nov", "Dec", "Jan",
              "Feb", "Mar", "Apr", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "NBA", "Game"}


def list_spec_from_text(text: str) -> dict | None:
    """X Studio fallback (user 2026-11-24: "top assists" posts went out with the season card): a post that ranks 3+
    players with a number each ("Jokic 9.5, Cade 8.7, Trae 8.7 ...") gets a list card of exactly those rows, in order."""
    t = str(text or "")
    rows, seen = [], set()
    for m in _LIST_ROW.finditer(t):
        name = m.group(1).strip()
        if name.split()[0] in _NOT_NAMES or name in seen:
            continue
        seen.add(name)
        rows.append({"name": name[:30], "value": m.group(2)})
    if len(rows) < 3:
        return None
    hits = [(m.start(), lab) for pat, lab in _LIST_STATS if (m := re.search(pat, t, re.I))]
    stat = min(hits)[1] if hits else None          # the stat named first ("Top scoring ... also tops threes" = points)
    title = f"Top projected {stat} tonight" if stat else "Our top projections tonight"
    return {"type": "list", "title": title, "rows": rows[:10], "note": "Projections, not picks"}


def season_card_spec(season: dict | None) -> dict | None:
    """Default X Studio graphic when the agent sent no card: the model's season numbers (v_public_summary 'season')."""
    if not season or not season.get("picks"):
        return None
    u, roi, beat = float(season.get("units") or 0), season.get("roi"), season.get("clv_beat")
    stats = [{"value": f"{int(season['wins'])}-{int(season['losses'])}", "label": "Record"},  # marketing_record row
             {"value": f"{'+' if u >= 0 else '-'}{abs(u):.1f}u", "label": "Units"}]
    if roi is not None:
        stats.append({"value": f"{'+' if roi >= 0 else '-'}{abs(float(roi)) * 100:.1f}%", "label": "ROI"})
    if beat is not None:
        stats.append({"value": f"{round(float(beat) * 100)}%", "label": "Lines moved our way"})
    kind = season.get("kind")
    if kind == "backtest":      # edge rule v2 (2026-11-18): backtested numbers are always labelled as such
        return {"type": "stats", "title": "Upgraded model · backtest", "stats": stats,
                "note": f"{int(season['picks']):,} edges on {season['card_label'].split('backtest ')[-1]} lines · live from {season['live_start']}"}
    if kind == "live":
        return {"type": "stats", "title": "Every edge, graded at the price we posted", "stats": stats,
                "note": f"{int(season['picks']):,} edges {season['label']} · losses included"}
    return {"type": "stats", "title": "Every pick, graded at the price we posted",
            "stats": stats, "note": f"{int(season['picks']):,} props since Nov 8 · losses included"}


NEG = "#F2716B"              # losses / negative bars (the site's destructive red)


def _num_label(v: float) -> str:
    return f"{v:+.1f}" if abs(v) < 100 else f"{v:+.0f}"


def bars_html(rows: list[dict]) -> str:
    """Horizontal bar chart (X Studio 'bars' card, sql/068): label, bar scaled to the largest |value|, value text.
    Negative values grow left from a center line when any row is negative, in red; otherwise bars start at the left."""
    rows = rows[:12]
    vals = [float(r.get("value") or 0) for r in rows]
    top = max((abs(v) for v in vals), default=1) or 1
    neg = any(v < 0 for v in vals)
    h = 74 if len(rows) <= 9 else 52
    out = []
    for r, v in zip(rows, vals):
        txt = _e(str(r.get("display") or _num_label(v) if neg else r.get("display") or fmt_num(v))[:12])
        frac = abs(v) / top
        color = NEG if v < 0 else "#ADE74E"
        if neg:
            half = f'{frac * 50:.1f}%'
            bar = (f'<div style="position:absolute;top:8px;bottom:8px;{"right:50%" if v < 0 else "left:50%"};width:{half};'
                   f'background:{color};border-radius:{"6px 0 0 6px" if v < 0 else "0 6px 6px 0"}"></div>'
                   '<div style="position:absolute;left:50%;top:0;bottom:0;width:2px;background:#3a4652"></div>')
        else:
            bar = (f'<div style="position:absolute;top:8px;bottom:8px;left:0;width:{frac * 100:.1f}%;background:{color};'
                   'border-radius:0 6px 6px 0"></div>')
        out.append(
            f'<div style="display:flex;align-items:center;gap:18px;height:{h}px">'
            f'<div style="width:250px;text-align:right;font-family:\'Barlow Condensed\';font-weight:700;font-size:{h * .56:.0f}px;'
            f'text-transform:uppercase;white-space:nowrap;overflow:hidden">{_e(str(r.get("label", ""))[:24])}</div>'
            f'<div style="flex:1;position:relative;height:100%">{bar}</div>'
            f'<div class="mono" style="width:120px;font-size:{h * .5:.0f}px;color:{color}">{txt}</div></div>')
    return f'<div class="panel" style="margin-top:34px;padding:26px 28px;display:flex;flex-direction:column;gap:8px">{"".join(out)}</div>'


def line_svg(points: list[dict], y_label: str | None = None, w: int = 952, h: int = 720) -> str:
    """Line chart (X Studio 'line' card, sql/068): running total over time, zero line, area fill, first/last labels."""
    pts = [(str(p.get("x", ""))[:10], float(p.get("y") or 0)) for p in points[:60]]
    if len(pts) < 2:
        return ""
    ys = [y for _, y in pts]
    lo, hi = min(min(ys), 0.0), max(max(ys), 0.0)
    pad = (hi - lo) * 0.12 or 1
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 70, 40, 110, 60
    X = lambda i: L + (w - L - R) * i / (len(pts) - 1)
    Y = lambda v: T + (h - T - B) * (hi - v) / (hi - lo)
    line = " ".join(f"{X(i):.1f},{Y(y):.1f}" for i, (_, y) in enumerate(pts))
    area = f"{X(0):.1f},{Y(0):.1f} {line} {X(len(pts) - 1):.1f},{Y(0):.1f}"
    step = max(1, round(len(pts) / 6))
    anchor = lambda i: "start" if i == 0 else "end" if i == len(pts) - 1 else "middle"
    ticks = "".join(f'<text x="{X(i):.1f}" y="{h - 22}" text-anchor="{anchor(i)}" fill="#9AA4AE" font-size="22" '
                    f'font-family="JetBrains Mono">{_e(x)}</text>'
                    for i, (x, _) in enumerate(pts) if i % step == 0 or i == len(pts) - 1)
    last_x, last_y = X(len(pts) - 1), Y(ys[-1])
    col = "#ADE74E" if ys[-1] >= 0 else NEG
    lab = _e((y_label or "")[:24])
    return f"""
<div class="panel" style="margin-top:34px;padding:18px 14px">
<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">
  <defs><linearGradient id="ga" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{col}" stop-opacity=".35"/>
  <stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient></defs>
  <line x1="{L}" x2="{w - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#3a4652" stroke-width="2" stroke-dasharray="6 6"/>
  <text x="{L - 12}" y="{Y(0) + 8:.1f}" text-anchor="end" fill="#9AA4AE" font-size="22" font-family="JetBrains Mono">0</text>
  <polygon points="{area}" fill="url(#ga)"/>
  <polyline points="{line}" fill="none" stroke="{col}" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/>
  <circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="11" fill="{col}" stroke="#090E12" stroke-width="4"/>
  <text x="{L - 40}" y="62" fill="{col}" font-size="56" font-weight="700"
        font-family="JetBrains Mono">{_e(_num_label(ys[-1]))}<tspan fill="#9AA4AE" font-size="30">{(" " + lab) if lab else ""}</tspan></text>
  {ticks}
</svg></div>"""


def studio_card(spec: dict, day_label: str) -> str:
    """X Studio graphic: the 2026-12-14 redesign (studio_cards.py, user: "kinda ugly and blocky"). The old layout below
    stays as studio_card_v1 for reference."""
    from .studio_cards import card
    return card(spec, day_label)


def studio_card_v1(spec: dict, day_label: str) -> str:
    """X Studio graphic (sql/039): `stats` = up to 4 big numbers, `list` = up to 10 ranked rows (name, team, value)."""
    title = _e(str(spec.get("title", ""))[:70])
    note = spec.get("note")
    note_html = (f'<div class="muted" style="font-size:26px;margin-top:26px;line-height:1.35">{_e(str(note)[:90])}</div>'
                 if note else "")
    if spec.get("type") == "list":
        rows = spec.get("rows") or []
        size = 40 if len(rows) <= 5 else 30
        pad = "22px 28px" if len(rows) <= 5 else "12px 24px"
        items = "".join(
            f'<div class="panel" style="display:flex;align-items:center;gap:22px;padding:{pad};margin-top:12px">'
            f'<div class="mono lime" style="font-size:{size}px;width:52px">{k + 1}</div>'
            f'<div style="flex:1;font-family:\'Barlow Condensed\';font-weight:700;font-size:{size + 4}px;text-transform:uppercase">'
            f'{_e(str(r.get("name", ""))[:30])}'
            + (f' <span class="muted" style="font-size:{size - 8}px">{_e(str(r.get("team"))[:4])}</span>' if r.get("team") else "")
            + f'</div><div class="mono" style="font-size:{size + 4}px">{_e(str(r.get("value", ""))[:12])}</div></div>'
            for k, r in enumerate(rows[:10]))
        main = f'<div style="margin-top:30px">{items}</div>'
    elif spec.get("type") == "bars":
        main = bars_html(spec.get("rows") or [])
    elif spec.get("type") == "line":
        main = line_svg(spec.get("points") or [], spec.get("y_label"))
    else:
        stats = (spec.get("stats") or [])[:4]
        cols = 2 if len(stats) in (2, 4) else max(len(stats), 1)
        tiles = "".join(
            f'<div class="panel" style="padding:30px 30px"><div class="label">{_e(str(s.get("label", ""))[:28])}</div>'
            f'<div class="mono lime" style="font-size:{86 if cols <= 2 else 64}px;margin-top:8px">{_e(str(s.get("value", ""))[:14])}</div></div>'
            for s in stats)
        main = f'<div style="display:grid;grid-template-columns:repeat({cols},1fr);gap:18px;margin-top:44px">{tiles}</div>'
    body = f"""
{header(None, day_label)}
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:{84 if len(title) <= 34 else 66}px;line-height:1;margin-top:56px;text-transform:uppercase">{title}</div>
{main}
{note_html}
{footer()}"""
    return page(body)


def chrome_path() -> str:
    for c in (os.environ.get("CHROME"), shutil.which("google-chrome"), shutil.which("chromium"),
              shutil.which("chromium-browser"), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if c and os.path.exists(c):
            return c
    raise RuntimeError("no Chrome/Chromium found (set CHROME)")


STORY_W, STORY_H = 1080, 1920


def story_frame(card_png: bytes) -> str:
    """Instagram Story (9:16): the 4:5 card shrunk a little and centered on the brand background, so the phone shows
    the whole card instead of zooming/cropping it (user 2026-11-17) and Story UI (top bar, reply box) stays clear of it."""
    import base64
    src = "data:image/png;base64," + base64.b64encode(card_png).decode()
    css = BASE_CSS % {"w": STORY_W, "h": STORY_H}
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{css}'
            '.story{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}'
            '.story img{width:1000px;height:1250px;border-radius:28px;border:1px solid #2a343e;'
            'box-shadow:0 30px 90px rgba(0,0,0,.55),0 0 60px rgba(173,231,78,.10)}</style></head>'
            f'<body><div class="bg"></div><div class="grid"></div><div class="story"><img src="{src}"></div></body></html>')


def render(html_doc: str, out_png: Path, w: int = W, h: int = H) -> Path:
    """Screenshot an HTML document with headless Chrome (fonts load from Google Fonts)."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "card.html"
        src.write_text(html_doc, encoding="utf-8")
        cmd = [chrome_path(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-sandbox",
               "--virtual-time-budget=8000", f"--window-size={w},{h}", f"--screenshot={out_png.resolve()}",
               src.resolve().as_uri()]
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    if not out_png.exists():
        raise RuntimeError(f"render failed: {out_png}")
    return out_png
