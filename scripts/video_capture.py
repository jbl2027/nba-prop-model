"""Launch-video screenshots (user 2026-11-21, tool week): sign into the LIVE site as the demo member, step through each
tool like a user would, and save phone-size high-DPI screenshots + the box of whatever the step is about (for the
zoom / tap cursor in video/). Read-only on the site.
    python -m scripts.video_capture [--tool pp,boost,...] [--player "Name"] [--base https://theproppredictor.com] [--show]
-> data/video/<tool>/NN.png + manifest.json. Credentials VIDEO_DEMO_EMAIL / VIDEO_DEMO_PASSWORD from .env (never printed).
Run on a game day after the morning run (~10:30 AM ET) and before the first tip, so every tool has tonight's slate."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

OUT = Path("data/video")
W, H, DPR = 430, 932, 3          # iPhone Pro Max CSS size -> 1290 x 2796 PNGs (sharp at 1080 x 1920 after framing)


class Shots:
    def __init__(self, page: Page, tool: str):
        self.page, self.tool, self.n, self.steps = page, tool, 0, []
        self.dir = OUT / tool
        self.dir.mkdir(parents=True, exist_ok=True)
        for f in self.dir.glob("*.png"):
            f.unlink()

    def shot(self, caption: str, focus: str | None = None, tap: str | None = None, scroll_to: str | None = None) -> None:
        """Screenshot the viewport. focus = CSS/text selector of the area to zoom on; tap = element the cursor taps
        (box recorded BEFORE the click happens in the next step)."""
        p = self.page
        if scroll_to:                            # put the target near the top (scroll_into_view is a no-op if it's visible)
            p.locator(scroll_to).locator("visible=true").first.evaluate(
                "el => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 70)")
        p.wait_for_timeout(700)
        box = lambda sel: (b := p.locator(sel).locator("visible=true").first.bounding_box()) and {k: round(v, 1) for k, v in b.items()}
        self.n += 1
        name = f"{self.n:02d}.png"
        p.screenshot(path=str(self.dir / name))
        self.steps.append({"img": name, "caption": caption, "focus": box(focus) if focus else None, "tap": box(tap) if tap else None})
        print(f"  {self.tool} {name}: {caption}")

    def save(self, meta: dict) -> None:
        (self.dir / "manifest.json").write_text(json.dumps({"tool": self.tool, "viewport": {"w": W, "h": H, "dpr": DPR},
                                                            **meta, "steps": self.steps}, indent=1), encoding="utf-8")


def login(page: Page, base: str) -> None:
    page.goto(f"{base}/auth?tab=signin")
    page.fill("#email", os.environ["VIDEO_DEMO_EMAIL"])
    page.fill("#password", os.environ["VIDEO_DEMO_PASSWORD"])
    page.locator("form button[type=submit]").first.click()
    page.wait_for_url(lambda u: "/auth" not in u, timeout=30000)


def settle(page: Page) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)


def fair_odds(page: Page, base: str, player: str) -> None:
    s = Shots(page, "fair_odds")
    page.goto(f"{base}/tools"); settle(page)
    s.shot("Pick any player tonight", focus="#calc-player", tap="#calc-player")
    page.fill("#calc-player", player.split()[-1]); page.wait_for_timeout(1500)
    s.shot("Search tonight's slate", focus="#calc-player", tap="ul li button")
    page.locator("ul li button").first.click(); settle(page)
    s.shot("Our chance, fair odds and EV at the best book", focus="text=Our chance", scroll_to="text=Our chance")
    s.shot("Every line, our numbers", focus="text=Every line, our numbers", scroll_to="text=Every line, our numbers")
    s.shot("Every sportsbook side by side", focus="text=Sportsbook lines", scroll_to="text=Sportsbook lines")
    s.save({"title": "Fair Odds Calculator", "url": "theproppredictor.com/tools"})


def alt3pm(page: Page, base: str, _: str) -> None:
    s = Shots(page, "alt3pm")
    page.goto(f"{base}/tools?tool=alt3pm"); settle(page)
    s.shot("Every alt 3PM rung, priced off the main line", focus="text=Value rungs right now")
    s.shot("Rungs paying more than fair", focus="table", scroll_to="table")
    page.get_by_role("tab", name="Full ladders").first.click(); page.wait_for_timeout(1000)
    s.shot("Full ladder for every player", focus="section h3", scroll_to="section:has(h3) h3")
    s.save({"title": "Alt 3PM Ladder", "url": "theproppredictor.com/tools"})


def pp(page: Page, base: str, _: str) -> None:
    s = Shots(page, "pp")
    page.goto(f"{base}/tools?tool=pp"); settle(page)
    s.shot("Legs at 55%+ tonight", focus="text=Legs at 55%+ right now")
    s.shot("It builds the slip", focus="text=Your slip", scroll_to="text=Your slip")
    s.shot("EV, chance of profit and stake", focus="text=Suggested stake", scroll_to="text=Chance of any payout")
    s.shot("Every PrizePicks prop, best first", focus="text=Tonight's legs", scroll_to="text=Tonight's legs")
    s.save({"title": "PrizePicks Optimizer", "url": "theproppredictor.com/tools"})


def boost(page: Page, base: str, _: str) -> None:
    s = Shots(page, "boost")
    page.goto(f"{base}/tools?tool=boost"); settle(page)
    s.shot("Enter the promo", focus="text=Profit boost %", tap="text=Profit boost %")
    s.shot("We search every open prop at that book", focus="text=Best bets for this boost", scroll_to="text=Best bets for this boost")
    s.shot("Recommended, Most EV, Safest", focus="text=Recommended", tap="text=Load into the calculator", scroll_to="text=Recommended")
    page.get_by_text("Load into the calculator").first.click(); page.wait_for_timeout(1200)
    s.shot("EV with the boost, break-even boost, stake", focus="text=EV with the boost", scroll_to="text=EV with the boost")
    s.save({"title": "Boost Calculator", "url": "theproppredictor.com/tools"})


def player_research(page: Page, base: str, player: str) -> None:
    s = Shots(page, "player")
    page.goto(f"{base}/player"); settle(page)
    box = "input[placeholder='Search any NBA player']"
    s.shot("Search any NBA player", focus=box, tap=box)
    page.fill(box, player); page.wait_for_timeout(2000)
    s.shot("One search", focus=box, tap=".panel button")
    page.locator(".panel button").first.click(); settle(page)
    s.shot("Tonight's projection and lines", focus="h1, h2")
    page.evaluate("window.scrollBy(0, 700)"); page.wait_for_timeout(800)
    s.shot("Game log against the line")
    page.evaluate("window.scrollBy(0, 900)"); page.wait_for_timeout(800)
    s.shot("Every book, every game")
    s.save({"title": "NBA Player Research", "url": "theproppredictor.com/player"})


TOOLS = {"fair_odds": fair_odds, "player": player_research, "pp": pp, "boost": boost, "alt3pm": alt3pm}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tool", default=",".join(TOOLS))
    ap.add_argument("--player", default="Jalen Brunson")
    ap.add_argument("--base", default="https://theproppredictor.com")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    load_dotenv(".env")
    if not os.environ.get("VIDEO_DEMO_EMAIL"):
        raise SystemExit("VIDEO_DEMO_EMAIL / VIDEO_DEMO_PASSWORD missing from .env")
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=not a.show)
        ctx = b.new_context(viewport={"width": W, "height": H}, device_scale_factor=DPR, is_mobile=True, has_touch=True,
                            color_scheme="dark", user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                            "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
        page = ctx.new_page()
        login(page, a.base)
        for t in a.tool.split(","):
            try:
                TOOLS[t](page, a.base, a.player)
            except Exception as e:                     # noqa: BLE001 - one tool failing never blocks the others
                print(f"  {t} failed: {e}")
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
