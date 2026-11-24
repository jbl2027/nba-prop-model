"""Landscape site-tour video screenshots (user 2026-11-24: one pinned X video that shows the whole site).
Signs into the LIVE site as the demo member, visits each page at a 1600x900 desktop viewport (DPR 2) and saves a
full-page screenshot (capped height) plus, per scene, where the video should pan to and which box to highlight
(document coordinates, CSS px). Read-only on the site.
    python -m scripts.video_tour [--player "Franz Wagner"] [--base https://theproppredictor.com] [--show]
-> data/video/tour/<scene>.png + manifest.json; then `node render.mjs --tour` in video/.
Run on a game day after the morning run and before the first tip. Credentials VIDEO_DEMO_EMAIL / VIDEO_DEMO_PASSWORD
from .env (never printed)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

OUT = Path("data/video/tour")
W, H, DPR, MAX_H = 1600, 900, 2, 2400


def box(p: Page, sels: str | list[str] | None, grow: tuple[int, int, int, int] = (0, 0, 0, 0)) -> dict | None:
    """Union of the selectors' boxes in document coordinates, grown by (left, top, right, bottom) CSS px."""
    if not sels:
        return None
    y0, bs = p.evaluate("window.scrollY"), []
    for sel in [sels] if isinstance(sels, str) else sels:
        b = p.locator(sel).locator("visible=true").first.bounding_box()
        if b:
            bs.append(b)
    if not bs:
        return None
    x1, y1 = min(b["x"] for b in bs) - grow[0], min(b["y"] for b in bs) - grow[1]
    x2, y2 = max(b["x"] + b["width"] for b in bs) + grow[2], max(b["y"] + b["height"] for b in bs) + grow[3]
    return {"x": round(x1, 1), "y": round(y1 + y0, 1), "width": round(x2 - x1, 1), "height": round(y2 - y1, 1)}


class Tour:
    def __init__(self, page: Page, base: str):
        self.p, self.base, self.scenes = page, base, []
        OUT.mkdir(parents=True, exist_ok=True)
        for f in OUT.glob("*.png"):
            f.unlink()

    def go(self, path: str) -> None:
        self.p.goto(self.base + path)
        self.p.wait_for_load_state("networkidle")
        self.p.wait_for_timeout(2500)

    def shot(self, sid: str, focus: str | list[str] | None = None, pan_to: str | None = None, hide: list[str] | None = None,
             grow: tuple[int, int, int, int] = (0, 0, 0, 0), pan_extra: int = 0,
             start_at_pan: bool = False) -> None:
        """Full-page screenshot. pan_to: the video scrolls from the top until this element sits near the top of the frame."""
        p = self.p
        p.evaluate("window.scrollTo(0, 0)")
        p.wait_for_timeout(400)
        for sel in hide or []:            # e.g. the founding / paid-plan copy: no paid mentions until the user goes paid
            p.locator(sel).evaluate_all("els => els.forEach(e => e.style.display = 'none')")
        f, t = box(p, focus, grow), box(p, pan_to)
        doc_h = p.evaluate("document.documentElement.scrollHeight")
        h = min(doc_h, MAX_H)
        p.screenshot(path=str(OUT / f"{sid}.png"), full_page=True, clip={"x": 0, "y": 0, "width": W, "height": h})
        pan = max(0, min((t["y"] - 90 + pan_extra) if t else 0, h - H))
        self.scenes.append({"id": sid, "img": f"{sid}.png", "height": h, "pan": round(pan), "pan_from": round(pan) if start_at_pan else 0, "focus": f})
        print(f"  {sid}: h={h} pan={round(pan)} focus={'yes' if f else 'no'}")

    def save(self) -> None:
        (OUT / "manifest.json").write_text(json.dumps({"viewport": {"w": W, "h": H, "dpr": DPR}, "scenes": self.scenes}, indent=1),
                                           encoding="utf-8")


CARD = " >> xpath=ancestor::*[contains(@class,'rounded')][1]"


def run(t: Tour, player: str) -> None:
    p = t.p
    # signed out: the landing page's "two ways to price a prop" section (the page's founding / pricing blocks never show)
    t.go("/")
    t.shot("method", focus="text=Two ways to price a prop >> xpath=ancestor::section[1]", pan_to="text=Two ways to price a prop",
           start_at_pan=True, hide=["text=/Free during launch/"])
    # sign in
    p.goto(f"{t.base}/auth?tab=signin")
    p.fill("#email", os.environ["VIDEO_DEMO_EMAIL"])
    p.fill("#password", os.environ["VIDEO_DEMO_PASSWORD"])
    p.locator("form button[type=submit]").first.click()
    p.wait_for_url(lambda u: "/auth" not in u, timeout=30000)
    t.go("/today")
    t.shot("today", focus="main a:has-text('PTS'), main div.rounded-lg:has-text('PTS') >> nth=0")
    t.go("/edges")
    t.shot("edges", focus="tbody tr:first-child", grow=(6, 4, 6, 4))
    p.locator("tbody tr").first.click()
    p.wait_for_timeout(1500)
    t.shot("books", focus="tbody tr:nth-child(2)")
    t.go("/tracker")
    t.shot("tracker", focus="table")
    t.go("/edge-results")
    t.shot("results", focus=["text=Cumulative profit (units)", "text=Month:"], grow=(12, 12, 12, 12), pan_to="text=Beat the close")
    t.go("/clv")
    t.shot("clv", focus=["text=Moved toward model", "text=Props with closing lines"], grow=(14, 14, 14, 70), pan_to="text=Moved toward model")
    t.go("/player")
    s = "input[placeholder='Search any NBA player']"
    p.fill(s, player)
    p.wait_for_timeout(2000)
    p.locator(".panel button").first.click()
    p.wait_for_load_state("networkidle")
    p.wait_for_timeout(3000)
    # no player photos in marketing (photo rights): hide the headshot
    t.shot("player", focus="text=Tonight's props", pan_to="text=Tonight's props", pan_extra=-60, grow=(12, 10, 1240, 520),
           hide=["main img[src*='headshot'], main img[src*='/players/'], main img[alt*='" + player.split()[-1] + "']"])
    t.go("/tools")
    p.fill("#calc-player", player.split()[-1])
    p.wait_for_timeout(1500)
    p.locator("ul li button").first.click()
    p.wait_for_load_state("networkidle")
    p.wait_for_timeout(2500)
    t.shot("fair_odds", focus=["text=/^Our chance ·/", "text=Books say"], grow=(18, 22, 205, 95))
    t.go("/tools?tool=pp")
    t.shot("pp", focus="text=Your slip" + CARD, pan_to="text=Your slip", pan_extra=-40)
    t.go("/tools?tool=boost")
    t.shot("boost", focus="text=Recommended" + CARD, pan_to="text=Best bets for this boost", pan_extra=-40)
    t.go("/tools?tool=alt3pm")
    t.shot("alt3pm", focus="table")
    t.go("/edges?sport=ncaab")
    t.shot("ncaab", focus="tbody tr:nth-child(2)", pan_to="text=Today ·")
    t.save()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--player", default="Franz Wagner")
    ap.add_argument("--base", default="https://theproppredictor.com")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    load_dotenv(".env")
    if not os.environ.get("VIDEO_DEMO_EMAIL"):
        raise SystemExit("VIDEO_DEMO_EMAIL / VIDEO_DEMO_PASSWORD missing from .env")
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=not a.show)
        ctx = b.new_context(viewport={"width": W, "height": H}, device_scale_factor=DPR, color_scheme="dark")
        run(Tour(ctx.new_page(), a.base), a.player)
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
