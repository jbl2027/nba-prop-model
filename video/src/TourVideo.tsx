// Landscape (1920x1080) whole-site tour for the pinned X post (user 2026-11-24). Screenshots + boxes from
// scripts/video_tour.py (desktop 1600x900 @2x, full page). No paid-plan mentions; backtest numbers labelled.
import React from "react";
import { AbsoluteFill, Audio, Easing, Img, Sequence, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";

export type Box = { x: number; y: number; width: number; height: number } | null;
export type Scene = { id: string; img: string; height: number; pan: number; pan_from?: number; focus: Box };
export type TourProps = { scenes: Scene[]; vw: number; vh: number; music: string | null };

type Copy = { kicker: string; title: string; accent?: string; body: string; frames?: number };
export const COPY: Record<string, Copy> = {
  method: { kicker: "How it works", title: "Two ways to price a prop.", accent: "We use both.",
    body: "We simulate every player's game 10,000 times, then blend that with the no-vig price from 8 sportsbooks. A prop is flagged only when a book's price beats our fair odds by 3% or more.", frames: 210 },
  today: { kicker: "Today", title: "Tonight's slate", accent: "at a glance",
    body: "Every NBA game with its edges, plus the best college basketball value plays. Updated in the morning and again before tip." },
  edges: { kicker: "Edges", title: "Where the price", accent: "is wrong",
    body: "Our chance vs the book's, the expected return at the best price, and how strong the edge is. The strongest are tagged Best play." },
  books: { kicker: "Line shopping", title: "Every book,", accent: "side by side",
    body: "Open any prop to see each sportsbook's line and price, our chance at every line, and how the market has moved." },
  tracker: { kicker: "Picks tracker", title: "Daily picks,", accent: "tracked live",
    body: "New picks around 10 AM ET. Watch each line move after we post it, then settle when the game ends." },
  results: { kicker: "Edge results", title: "Every pick graded.", accent: "Losses included.",
    body: "Graded at the price we posted, one unit each. Profit curve, daily calendar, and splits by market, book and edge strength." },
  clv: { kicker: "Closing line value", title: "Did the market", accent: "move our way?",
    body: "Beating the closing line is the clearest early sign of a real edge. We track it on every flagged prop, every day." },
  player: { kicker: "Player research", title: "Any player,", accent: "one search",
    body: "Tonight's projections, the best line at each book, last-10 hit rates, and the full range of outcomes from 10,000 simulations.", frames: 195 },
  fair_odds: { kicker: "Fair odds calculator", title: "Is that price", accent: "actually fair?",
    body: "Pick a player, stat and line. Get our chance, the fair odds and the EV at your price, with every sportsbook next to it." },
  pp: { kicker: "PrizePicks optimizer", title: "Build a better", accent: "PrizePicks slip",
    body: "Legs our model gives 55%+, built into a 5- or 6-pick Flex with the EV and your chance of profit." },
  boost: { kicker: "Boost calculator", title: "Got a profit boost?", accent: "We'll find the bet.",
    body: "Enter the promo. We search every open prop at that book and show the best bets to use it on." },
  alt3pm: { kicker: "Alt 3PM ladder", title: "1+, 2+, 3+ threes.", accent: "Which rung is off?",
    body: "Every alt threes rung priced off the main line. We flag the ones paying more than they should." },
  ncaab: { kicker: "College basketball", title: "Every D-I game,", accent: "projected",
    body: "Our spread and total for every men's Division I game, with value flags against the market. New this season and still in testing." },
};

export const FPS = 30;
export const HOOK = 120, SCENE = 180, STATS = 210, OUTRO = 150;
const len = (s: Scene) => COPY[s.id]?.frames ?? SCENE;
export const tourDuration = (scenes: Scene[]) => HOOK + scenes.reduce((a, s) => a + len(s), 0) + STATS + OUTRO;

const LIME = "#ade74e", BG = "#0b0f14", INK = "#eceff2", MUTED = "#94a3b8";
const FONT = "'Barlow Condensed', 'Arial Narrow', sans-serif", BODY = "Inter, 'Segoe UI', sans-serif";
const FRAME_W = 1260, BAR = 40, FRAME_X = 590;

function Backdrop() {
  return <AbsoluteFill style={{ background: `radial-gradient(1400px 900px at 85% -10%, rgba(173,231,78,.14), transparent 60%), ${BG}` }}>
    <AbsoluteFill style={{ backgroundImage: "linear-gradient(rgba(255,255,255,.03) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.03) 1px, transparent 1px)", backgroundSize: "64px 64px" }} />
  </AbsoluteFill>;
}

function Brand({ size = 1, style }: { size?: number; style?: React.CSSProperties }) {
  return <div style={{ display: "flex", alignItems: "center", gap: 16 * size, ...style }}>
    <Img src={staticFile("logo.png")} style={{ height: 60 * size }} />
    <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 50 * size, letterSpacing: 2, color: INK }}>PROP<span style={{ color: LIME }}>PREDICTOR</span></div>
  </div>;
}

const fadeOut = (f: number, n: number) => interpolate(f, [n - 10, n], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

function Hook() {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const a = spring({ frame: f - 4, fps, config: { damping: 14 } }), b = spring({ frame: f - 14, fps, config: { damping: 14 } }), c = spring({ frame: f - 30, fps, config: { damping: 16 } });
  return <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", flexDirection: "column", opacity: fadeOut(f, HOOK) }}>
    <Brand style={{ opacity: a, marginBottom: 50 }} />
    <div style={{ fontFamily: FONT, fontWeight: 800, textTransform: "uppercase", textAlign: "center", lineHeight: 1 }}>
      <div style={{ fontSize: 112, color: INK, opacity: a, transform: `translateY(${(1 - a) * 50}px)` }}>NBA props, priced by a model.</div>
      <div style={{ fontSize: 112, color: LIME, opacity: b, transform: `translateY(${(1 - b) * 50}px)` }}>Every game. Every book.</div>
    </div>
    <div style={{ marginTop: 46, fontFamily: BODY, fontSize: 36, color: MUTED, opacity: c }}>A quick tour of everything on the site</div>
  </AbsoluteFill>;
}

function Browser({ scene, vw, vh, n }: { scene: Scene; vw: number; vh: number; n: number }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const k = FRAME_W / vw, frameH = vh * k;
  const enter = spring({ frame: f, fps, config: { damping: 20 } });
  const panEnd = Math.min(90, n - 70);
  const pan = interpolate(f, [18, panEnd], [scene.pan_from ?? 0, scene.pan], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) });
  const hl = scene.focus ? interpolate(f, [panEnd + 4, panEnd + 22], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) }) : 0;
  const fb = scene.focus && (() => {
    const pad = 6, x = Math.max(scene.focus.x * k - pad, 4), y = scene.focus.y * k - pad - scene.pan * k;
    const r = Math.min((scene.focus.x + scene.focus.width) * k + pad, FRAME_W - 4), b = Math.min(y + scene.focus.height * k + 2 * pad, frameH - 4);
    return { x, y: Math.max(y, 4), w: r - x, h: b - Math.max(y, 4) };
  })();
  // then zoom into the highlighted box so the site's text is readable on a phone (clamped: never shows past the frame)
  const z = fb ? interpolate(f, [panEnd + 26, panEnd + 52], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) }) : 0;
  const sMax = fb ? Math.max(1, Math.min((FRAME_W * 0.94) / fb.w, (frameH * 0.88) / fb.h, 1.6)) : 1;
  const sc = 1 + (sMax - 1) * z;
  const clampT = (t: number, size: number) => Math.min(0, Math.max(size - size * sc, t));
  const tx = fb ? clampT(FRAME_W / 2 - (fb.x + fb.w / 2) * sc, FRAME_W) : 0, ty = fb ? clampT(frameH / 2 - (fb.y + fb.h / 2) * sc, frameH) : 0;
  const top = (1080 - frameH - BAR) / 2;
  return <div style={{ position: "absolute", left: FRAME_X, top, width: FRAME_W, borderRadius: 16, overflow: "hidden", border: "2px solid #26313b",
    boxShadow: "0 50px 140px rgba(0,0,0,.65), 0 0 90px rgba(173,231,78,.10)", transform: `translateX(${(1 - enter) * 160}px)`, opacity: enter, background: "#0d1218" }}>
    <div style={{ height: BAR, display: "flex", alignItems: "center", gap: 9, padding: "0 16px", background: "#141b23", borderBottom: "1px solid #232d37" }}>
      {["#ff5f57", "#febc2e", "#28c840"].map(c => <div key={c} style={{ width: 12, height: 12, borderRadius: 9, background: c, opacity: 0.85 }} />)}
      <div style={{ marginLeft: 18, flex: 1, maxWidth: 520, height: 24, borderRadius: 7, background: "#0b1016", color: "#7b8794", fontFamily: BODY, fontSize: 14,
        display: "flex", alignItems: "center", paddingLeft: 12 }}>theproppredictor.com</div>
    </div>
    <div style={{ position: "relative", width: FRAME_W, height: frameH, overflow: "hidden" }}>
      <div style={{ position: "absolute", inset: 0, transformOrigin: "0 0", transform: `translate(${tx}px, ${ty}px) scale(${sc})` }}>
      <Img src={staticFile(`shots/tour/${scene.img}`)} style={{ position: "absolute", left: 0, top: -pan * k, width: FRAME_W, height: scene.height * k, display: "block" }} />
      {fb && <div style={{ position: "absolute", left: fb.x, top: fb.y, width: fb.w, height: fb.h, borderRadius: 12, border: `3px solid ${LIME}`, opacity: hl,
        boxShadow: `0 0 0 3000px rgba(0,0,0,${0.55 * hl}), 0 0 36px rgba(173,231,78,${0.45 * hl})` }} />}
      </div>
    </div>
  </div>;
}

function SceneView({ scene, i, total, vw, vh }: { scene: Scene; i: number; total: number; vw: number; vh: number }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const c = COPY[scene.id]!, n = len(scene);
  const a = spring({ frame: f - 6, fps, config: { damping: 16 } }), b = spring({ frame: f - 14, fps, config: { damping: 16 } }), d = spring({ frame: f - 24, fps, config: { damping: 18 } });
  return <AbsoluteFill style={{ opacity: fadeOut(f, n) }}>
    <div style={{ position: "absolute", left: 80, top: 0, bottom: 0, width: 460, display: "flex", flexDirection: "column", justifyContent: "center" }}>
      <div style={{ fontFamily: BODY, fontWeight: 600, fontSize: 22, letterSpacing: 3, textTransform: "uppercase", color: LIME, opacity: a }}>
        <span style={{ color: MUTED }}>{String(i + 1).padStart(2, "0")} / {String(total).padStart(2, "0")}</span>&nbsp;&nbsp;{c.kicker}</div>
      <div style={{ marginTop: 18, fontFamily: FONT, fontWeight: 800, fontSize: 76, lineHeight: 0.98, textTransform: "uppercase", color: INK,
        opacity: a, transform: `translateY(${(1 - a) * 30}px)` }}>{c.title}{c.accent && <><br /><span style={{ color: LIME, opacity: b }}>{c.accent}</span></>}</div>
      <div style={{ marginTop: 30, fontFamily: BODY, fontSize: 27, lineHeight: 1.45, color: "#c3ccd6", opacity: d, transform: `translateY(${(1 - d) * 20}px)` }}>{c.body}</div>
    </div>
    <Browser scene={scene} vw={vw} vh={vh} n={n} />
  </AbsoluteFill>;
}

// Numbers as shown on the site 2026-11-24 (Tracker / Edge Results, every flagged edge, 1 unit, morning price).
const STAT_ROWS = [{ value: "108-78", label: "record" }, { value: "+27.9u", label: "profit" }, { value: "+14.4%", label: "ROI" }, { value: "80%", label: "beat the closing line" }];

function Stats() {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const t = spring({ frame: f, fps, config: { damping: 16 } }), foot = spring({ frame: f - 40, fps, config: { damping: 18 } });
  return <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", flexDirection: "column", opacity: fadeOut(f, STATS) }}>
    <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 84, textTransform: "uppercase", color: INK, opacity: t }}>Every edge since <span style={{ color: LIME }}>Nov 8</span></div>
    <div style={{ display: "flex", gap: 34, marginTop: 56 }}>
      {STAT_ROWS.map((s, i) => { const a = spring({ frame: f - 10 - i * 7, fps, config: { damping: 15 } });
        return <div key={s.label} style={{ width: 360, padding: "40px 36px", borderRadius: 26, background: "#121821", border: "2px solid #26313b", textAlign: "center",
          opacity: a, transform: `translateY(${(1 - a) * 60}px)` }}>
          <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 104, lineHeight: 1, color: i === 0 ? INK : LIME }}>{s.value}</div>
          <div style={{ fontFamily: BODY, fontSize: 30, color: "#cbd5e1", marginTop: 12 }}>{s.label}</div>
        </div>; })}
    </div>
    <div style={{ marginTop: 50, fontFamily: BODY, fontSize: 27, color: MUTED, textAlign: "center", lineHeight: 1.5, opacity: foot }}>
      One unit per pick, graded at the price we posted. Nov 8-18 is a backtest; live since Nov 19 (31-21, +7.8u).<br />Every result is public on the site, losses included.</div>
  </AbsoluteFill>;
}

function Outro() {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const a = spring({ frame: f, fps, config: { damping: 14 } }), b = spring({ frame: f - 12, fps, config: { damping: 14 } });
  return <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", flexDirection: "column" }}>
    <Brand size={1.25} style={{ opacity: a }} />
    <div style={{ marginTop: 48, fontFamily: FONT, fontWeight: 800, fontSize: 110, textTransform: "uppercase", color: INK, lineHeight: 1, textAlign: "center",
      opacity: a, transform: `scale(${0.92 + 0.08 * a})` }}>All of it. <span style={{ color: LIME }}>One account.</span></div>
    <div style={{ marginTop: 26, fontFamily: BODY, fontSize: 38, color: MUTED, opacity: b }}>Free with an account</div>
    <div style={{ marginTop: 44, padding: "24px 60px", borderRadius: 22, background: LIME, color: "#13200a", fontFamily: FONT, fontWeight: 800, fontSize: 66, opacity: b }}>theproppredictor.com</div>
  </AbsoluteFill>;
}

export const TourVideo: React.FC<TourProps> = ({ scenes, vw, vh, music }) => {
  const total = tourDuration(scenes);
  let at = HOOK;
  const starts = scenes.map(s => { const x = at; at += len(s); return x; });
  return <AbsoluteFill style={{ background: BG }}>
    <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@700;800&family=Inter:wght@400;600&display=swap" rel="stylesheet" />
    <Backdrop />
    {music && <Audio src={staticFile(music)} volume={(fr) => interpolate(fr, [0, 15, total - 45, total], [0, 0.5, 0.5, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} />}
    <Sequence durationInFrames={HOOK}><Hook /></Sequence>
    {scenes.map((s, i) => <Sequence key={s.id} from={starts[i]} durationInFrames={len(s)}><SceneView scene={s} i={i} total={scenes.length} vw={vw} vh={vh} /></Sequence>)}
    <Sequence from={at} durationInFrames={STATS}><Stats /></Sequence>
    <Sequence from={at + STATS} durationInFrames={OUTRO}><Outro /></Sequence>
  </AbsoluteFill>;
};
