"""X Studio cards, redesigned (2026-12-14, user: the old ones were "kinda ugly and blocky ... make it more aesthetic").

Same specs as before (sql/068 checks them): `stats` (1-4 {value, label}), `list` (1-10 {name, team?, value}),
`bars` (2-12 {label, value, display?}), `line` (2-60 {x, y}, y_label?), plus title and note. Optional `kicker`
(a short eyebrow line above the title; a default per type otherwise).

Look: editorial, not dashboard. Sentence-case title in Inter Tight, one accent color, hairlines instead of boxes,
content spread over the whole card (no empty bottom half), tabular numbers, a quiet footer with the 21+ line.
"""
from __future__ import annotations

import html
import math

from . import cards

W, H = cards.W, cards.H
LIME, CORAL, INK, MUTED, FAINT, LINE = "#B6F25A", "#FF7A70", "#F3F5F7", "#8C97A3", "#5B6672", "#1E262E"
FONTS = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Inter+Tight:wght@600;700;800&display=swap"
KICKER = {"stats": "By the numbers", "list": "Leaderboard", "bars": "Breakdown", "line": "Trend"}

CSS = f"""
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{W}px;height:{H}px;background:#0A0E12;overflow:hidden}}
body{{font-family:Inter,sans-serif;color:{INK};position:relative;font-feature-settings:"tnum" 1,"ss01" 1}}
.glow{{position:absolute;inset:0;background:
  radial-gradient(760px 520px at 88% -6%,rgba(182,242,90,.16),transparent 62%),
  radial-gradient(620px 520px at -10% 108%,rgba(91,140,255,.07),transparent 60%),
  linear-gradient(180deg,#0D1217 0%,#0A0E12 55%)}}
.wrap{{position:relative;height:100%;padding:72px 80px 56px;display:flex;flex-direction:column}}
.top{{display:flex;justify-content:space-between;align-items:center}}
.brand{{display:flex;align-items:center;gap:14px;font-weight:600;font-size:27px;letter-spacing:-.3px}}
.brand img{{height:42px}}
.date{{font-size:24px;color:{MUTED};font-weight:500}}
.kicker{{margin-top:64px;font-size:22px;font-weight:600;letter-spacing:3.2px;text-transform:uppercase;color:{LIME}}}
.title{{font-family:'Inter Tight';font-weight:700;letter-spacing:-2.2px;line-height:1.03;margin-top:18px;max-width:900px}}
.main{{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:center;padding:30px 0 6px}}
.note{{font-size:25px;line-height:1.45;color:{MUTED};max-width:860px}}
.foot{{display:flex;justify-content:space-between;align-items:flex-end;border-top:1px solid {LINE};padding-top:26px;margin-top:30px}}
.url{{font-weight:600;font-size:25px;letter-spacing:-.2px}}
.url span{{color:{LIME}}}
.fine{{font-size:16px;color:{FAINT};text-align:right;line-height:1.5}}
.num{{font-family:'Inter Tight';font-weight:700;letter-spacing:-1.5px}}
"""


def _e(s) -> str:
    return html.escape("" if s is None else str(s))


def _page(body: str) -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8"><link href="{FONTS}" rel="stylesheet"><style>{CSS}</style>'
            f'</head><body><div class="glow"></div><div class="wrap">{body}</div></body></html>')


def _head(day_label: str, kicker: str, title: str) -> str:
    size = 84 if len(title) <= 30 else 72 if len(title) <= 48 else 62
    return (f'<div class="top"><div class="brand"><img src="{cards._logo_uri()}">PropPredictor</div>'
            f'<div class="date">{_e(day_label)}</div></div>'
            f'<div class="kicker">{_e(kicker[:40])}</div><div class="title" style="font-size:{size}px">{_e(title[:70])}</div>')


def _foot() -> str:
    return ('<div class="foot"><div class="url">theproppredictor<span>.com</span></div>'
            '<div class="fine">Model numbers, not a guarantee.<br>21+ · Gamble responsibly · 1-800-GAMBLER</div></div>')


# ---------- the four bodies ----------
def _stats(stats: list[dict]) -> str:
    stats = stats[:4]
    if not stats:
        return ""
    hero, rest = stats[0], stats[1:]
    out = (f'<div class="num" style="font-size:{230 if len(str(hero.get("value", ""))) <= 6 else 170}px;line-height:.92;color:{LIME}">'
           f'{_e(str(hero.get("value", ""))[:14])}</div>'
           f'<div style="font-size:32px;color:{INK};font-weight:500;margin-top:18px">{_e(str(hero.get("label", ""))[:28])}</div>')
    if rest:
        cols = "".join(
            f'<div style="flex:1;padding:30px 0 0 {0 if i == 0 else 34}px;{"border-left:1px solid " + LINE + ";" if i else ""}">'
            f'<div class="num" style="font-size:68px;line-height:1">{_e(str(s.get("value", ""))[:14])}</div>'
            f'<div style="font-size:22px;color:{MUTED};margin-top:12px;font-weight:500">{_e(str(s.get("label", ""))[:28])}</div></div>'
            for i, s in enumerate(rest))
        out += f'<div style="display:flex;margin-top:64px;border-top:1px solid {LINE}">{cols}</div>'
    return out


def _list(rows: list[dict]) -> str:
    rows = rows[:10]
    n = len(rows)
    fs = 42 if n <= 5 else 34 if n <= 7 else 28
    pad = 26 if n <= 5 else 18 if n <= 7 else 12
    items = []
    for k, r in enumerate(rows):
        team = f'<span style="font-size:{fs * .5:.0f}px;color:{MUTED};font-weight:600;letter-spacing:1px;margin-left:14px">{_e(str(r.get("team"))[:4])}</span>' if r.get("team") else ""
        items.append(
            f'<div style="display:flex;align-items:baseline;padding:{pad}px 0;{"border-top:1px solid " + LINE + ";" if k else ""}">'
            f'<div class="num" style="width:{fs * 1.5:.0f}px;font-size:{fs * .72:.0f}px;color:{LIME if k == 0 else FAINT}">{k + 1:02d}</div>'
            f'<div style="flex:1;font-size:{fs}px;font-weight:600;letter-spacing:-.6px;white-space:nowrap;overflow:hidden">'
            f'{_e(str(r.get("name", ""))[:30])}{team}</div>'
            f'<div class="num" style="font-size:{fs * 1.05:.0f}px;color:{LIME if k == 0 else INK}">{_e(str(r.get("value", ""))[:12])}</div></div>')
    return "".join(items)


def _bars(rows: list[dict]) -> str:
    rows = rows[:12]
    vals = [float(r.get("value") or 0) for r in rows]
    top = max((abs(v) for v in vals), default=1) or 1
    n = len(rows)
    fs, track, gap = (30, 16, 34) if n <= 6 else (24, 12, 22) if n <= 9 else (20, 10, 14)
    out = []
    for k, (r, v) in enumerate(zip(rows, vals)):
        col = CORAL if v < 0 else LIME
        txt = str(r.get("display") or cards.fmt_num(v))[:12]
        alpha = 1 if k == 0 else .78
        out.append(
            f'<div style="margin-top:{0 if k == 0 else gap}px">'
            f'<div style="display:flex;justify-content:space-between;align-items:baseline;font-size:{fs}px">'
            f'<div style="font-weight:500;color:{INK}">{_e(str(r.get("label", ""))[:24])}</div>'
            f'<div class="num" style="font-size:{fs * 1.15:.0f}px;color:{col}">{_e(txt)}</div></div>'
            f'<div style="margin-top:12px;height:{track}px;border-radius:99px;background:#161D24;overflow:hidden">'
            f'<div style="height:100%;width:{max(abs(v) / top, .015) * 100:.1f}%;border-radius:99px;opacity:{alpha};'
            f'background:linear-gradient(90deg,{col}99,{col})"></div></div></div>')
    return "".join(out)


def _smooth(pts: list[tuple[float, float]]) -> str:
    """Monotone cubic (Fritsch-Carlson) path: smooth, but never bulges past a point (no fake peaks or dips)."""
    n = len(pts)
    if n < 3:
        return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    d = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
    m = [d[0]] + [0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)] + [d[-1]]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        if a * a + b * b > 9:
            t = 3 / math.sqrt(a * a + b * b)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    out = f"M{xs[0]:.1f},{ys[0]:.1f}"
    for i in range(n - 1):
        h = (xs[i + 1] - xs[i]) / 3
        out += (f" C{xs[i] + h:.1f},{ys[i] + m[i] * h:.1f} {xs[i + 1] - h:.1f},{ys[i + 1] - m[i + 1] * h:.1f} "
                f"{xs[i + 1]:.1f},{ys[i + 1]:.1f}")
    return out


def _ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    """Round axis values inside [lo, hi] (1 / 2 / 2.5 / 5 x 10^k steps)."""
    raw = (hi - lo) / n or 1
    mag = 10 ** math.floor(math.log10(raw))
    step = next(k * mag for k in (1, 2, 2.5, 5, 10) if k * mag >= raw)
    first = math.ceil(lo / step) * step
    return [round(first + i * step, 6) for i in range(int((hi - first) / step) + 1)]


def _nice(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 100 or float(v).is_integer() else f"{v:,.1f}"


def _line(points: list[dict], y_label: str | None) -> str:
    pts = [(str(p.get("x", ""))[:10], float(p.get("y") or 0)) for p in points[:60]]
    if len(pts) < 2:
        return ""
    ys = [y for _, y in pts]
    lo, hi = min(ys), max(ys)
    crosses = lo < 0 < hi
    if crosses or (lo >= 0 and lo < (hi - lo) * 0.35):      # near zero: keep the zero line in view
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    pad = (hi - lo) * 0.14 or abs(hi) * 0.1 or 1
    lo, hi = lo - pad, hi + pad * 0.6
    w, h, L, R, T, B = 920, 500, 8, 70, 20, 56
    X = lambda i: L + (w - L - R) * i / (len(pts) - 1)          # noqa: E731
    Y = lambda v: T + (h - T - B) * (hi - v) / (hi - lo)        # noqa: E731
    xy = [(X(i), Y(y)) for i, (_, y) in enumerate(pts)]
    path = _smooth(xy)
    area = f"{path} L{xy[-1][0]:.1f},{h - B} L{xy[0][0]:.1f},{h - B} Z"
    col = LIME if ys[-1] >= (0 if crosses or lo < 0 else ys[0]) or ys[-1] >= 0 else CORAL
    grid = ""
    for v in _ticks(lo, hi, 5):
        grid += (f'<line x1="{L}" x2="{w - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{LINE}" stroke-width="2"/>'
                 f'<text x="{w - R + 14}" y="{Y(v) + 7:.1f}" fill="{FAINT}" font-size="20" font-family="Inter">{_e(_nice(v))}</text>')
    zero = (f'<line x1="{L}" x2="{w - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{MUTED}" stroke-width="2" stroke-dasharray="4 8"/>'
            if lo < 0 < hi else "")
    step = max(1, math.ceil(len(pts) / 5))
    ticks = "".join(
        f'<text x="{X(i):.1f}" y="{h - 14}" text-anchor="{"start" if i == 0 else "end" if i == len(pts) - 1 else "middle"}" '
        f'fill="{FAINT}" font-size="21" font-family="Inter">{_e(x)}</text>'
        for i, (x, _) in enumerate(pts) if (i % step == 0 and len(pts) - 1 - i >= step * .6) or i == len(pts) - 1)
    lx, ly = xy[-1]
    last = (("+" if ys[-1] > 0 else "") if min(ys) < 0 else "") + _nice(ys[-1])
    hero = (f'<div style="display:flex;align-items:baseline;gap:16px;margin-bottom:26px">'
            f'<div class="num" style="font-size:120px;line-height:.9;color:{col}">{_e(last)}</div>'
            f'<div style="font-size:28px;color:{MUTED};font-weight:500">{_e((y_label or "")[:24])}'
            f'<span style="color:{FAINT}"> · {_e(pts[-1][0])}</span></div></div>')
    return hero + f"""
<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="overflow:visible">
  <defs>
    <linearGradient id="fa" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{col}" stop-opacity=".28"/>
      <stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient>
    <filter id="gl" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="7"/></filter>
  </defs>
  {grid}{zero}
  <path d="{area}" fill="url(#fa)"/>
  <path d="{path}" fill="none" stroke="{col}" stroke-width="10" stroke-opacity=".35" filter="url(#gl)"/>
  <path d="{path}" fill="none" stroke="{col}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="{lx:.1f}" cy="{ly:.1f}" r="16" fill="{col}" fill-opacity=".18"/>
  <circle cx="{lx:.1f}" cy="{ly:.1f}" r="8" fill="{col}" stroke="#0A0E12" stroke-width="3"/>
  {ticks}
</svg>"""


def card(spec: dict, day_label: str) -> str:
    kind = spec.get("type") or "stats"
    body = {"list": lambda: _list(spec.get("rows") or []), "bars": lambda: _bars(spec.get("rows") or []),
            "line": lambda: _line(spec.get("points") or [], spec.get("y_label"))}.get(kind, lambda: _stats(spec.get("stats") or []))()
    note = spec.get("note")
    note_html = f'<div class="note" style="margin-top:36px">{_e(str(note)[:90])}</div>' if note else ""
    head = _head(day_label, str(spec.get("kicker") or KICKER.get(kind, "")), str(spec.get("title", "")))
    return _page(f'{head}<div class="main">{body}{note_html}</div>{_foot()}')
