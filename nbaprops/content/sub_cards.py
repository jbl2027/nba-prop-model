"""r/PropPredictor graphics (2026-12-14): a table card in the X Studio look (studio_cards.py: editorial, Inter, one
accent). Used by subreddit.py for the rankings, alt-line, minutes and matchup posts.

spec = {title, kicker, note?, cols: [{label, align?: 'l'|'r', w?: css width, accent?: bool}], rows: [[cell, ...]]}
A cell is a string, or {"v": text, "tone": "up"|"down"|"muted"|"accent", "sub": small second line}.
"""
from __future__ import annotations

from . import studio_cards as sc

_TONE = {"up": sc.LIME, "down": sc.CORAL, "muted": sc.MUTED, "accent": sc.LIME}


def _cell(c, col: dict, fs: int, first_row: bool) -> str:
    c = c if isinstance(c, dict) else {"v": c}
    color = _TONE.get(c.get("tone")) or (sc.LIME if col.get("accent") and first_row else sc.INK)
    align = "right" if col.get("align") == "r" else "left"
    num = ' class="num"' if col.get("align") == "r" else ""
    sub = (f'<div style="font-size:{fs * .55:.0f}px;color:{sc.MUTED};font-weight:500;margin-top:4px;letter-spacing:0">'
           f'{sc._e(str(c["sub"])[:40])}</div>' if c.get("sub") else "")
    weight = 600 if align == "left" else 700
    return (f'<td style="text-align:{align};color:{color};font-size:{fs}px;font-weight:{weight};'
            f'{"width:" + col["w"] + ";" if col.get("w") else ""}white-space:nowrap;overflow:hidden;'
            f'text-overflow:ellipsis;max-width:0"><div{num} style="overflow:hidden;text-overflow:ellipsis">'
            f'{sc._e(str(c.get("v", ""))[:34])}</div>{sub}</td>')


def table_card(spec: dict, day_label: str) -> str:
    cols, rows = spec["cols"], spec["rows"][:25]
    n = len(rows)
    has_sub = any(isinstance(c, dict) and c.get("sub") for r in rows for c in r)
    fs = 34 if n <= 5 else 30 if n <= 8 else 26 if n <= 12 else 22 if n <= 20 else 21
    pad = (24 if has_sub else 28) if n <= 5 else 16 if n <= 8 else 11 if n <= 12 else 6 if n <= 20 else 5
    head = "".join(f'<th style="text-align:{"right" if c.get("align") == "r" else "left"};font-size:17px;'
                   f'font-weight:600;letter-spacing:2px;text-transform:uppercase;color:{sc.FAINT};padding:0 0 14px;'
                   f'{"width:" + c["w"] + ";" if c.get("w") else ""}">{sc._e(c["label"])}</th>' for c in cols)
    body = "".join(
        f'<tr style="{"border-top:1px solid " + sc.LINE if k else ""}">'
        + "".join(_cell(c, col, fs, k == 0).replace("<td style=\"", f'<td style="padding:{pad}px 12px {pad}px 0;', 1)
                  for c, col in zip(r, cols)) + "</tr>"
        for k, r in enumerate(rows))
    note = spec.get("note")
    note_html = f'<div class="note" style="margin-top:26px;font-size:22px">{sc._e(str(note)[:120])}</div>' if note else ""
    css = ('<style>.tbl{width:100%;border-collapse:collapse;table-layout:fixed}'
           f'.tbl thead tr{{border-bottom:1px solid {sc.LINE}}}'
           '.kicker{margin-top:' + ("40px" if n > 12 else "64px") + '}</style>')
    title = str(spec.get("title", ""))
    head_html = sc._head(day_label, str(spec.get("kicker") or ""), title)
    if n > 12:                                    # long tables: a smaller title so the rows fit
        head_html = head_html.replace("font-size:84px", "font-size:60px").replace("font-size:72px", "font-size:56px")
    return sc._page(f'{css}{head_html}<div class="main" style="justify-content:flex-start;padding-top:{26 if n > 12 else 40}px">'
                    f'<table class="tbl"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{note_html}</div>'
                    f'{sc._foot()}')
