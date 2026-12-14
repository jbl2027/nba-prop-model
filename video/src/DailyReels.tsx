// Daily Instagram Reels (2026-12-14, user: entertaining data reels, 3+ a day; picks move to Stories).
// Three formats, each filled with one day's data:
//   SimReel     "We simulated it 10,000 times": a player's simulated outcomes pile up live, the book's line drops in.
//   QuizReel    "Over or under?": last 10 games build against tonight's line, 3-second countdown, the model's answer.
//   RevealReel  "Last night's calls": yesterday's posted props flip to hit / miss with the real stat line.
// SAFE AREA: everything that matters sits inside SAFE (x 90..930, y 260..1360). Instagram covers the top ~250 px
// (Reels header), the bottom ~560 px (caption, username, audio) and a ~150 px column on the right (like / comment /
// share). `guides: true` draws those zones for checking stills; never on for real renders.
import React from "react";
import { AbsoluteFill, Audio, Easing, Img, continueRender, delayRender, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";

export const FPS = 30;
const LIME = "#ade74e", RED = "#ff5d5d", BG = "#0b0f14", INK = "#eceff2", MUTED = "#94a3b8", DIM = "#334155";
const FONT = "'Barlow Condensed', 'Arial Narrow', sans-serif", BODY = "Inter, 'Segoe UI', sans-serif";
export const SAFE = { x: 90, y: 260, w: 840, h: 1100 };

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const ease = (f: number, a: number, b: number) => interpolate(f, [a, b], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });

// ---------- shared pieces ----------
// Web fonts, bundled (public/fonts, latin subset): every frame waits until they're loaded (a Google Fonts <link> raced the
// first frames and they rendered in Arial, wider text).
let fontsReady: Promise<void> | null = null;
const loadFonts = () => fontsReady ??= Promise.all([["Barlow Condensed", "600"], ["Barlow Condensed", "700"], ["Barlow Condensed", "800"],
  ["Inter", "400"], ["Inter", "600"], ["Inter", "700"]].map(([fam, w]) =>
    new FontFace(fam!, `url(${staticFile(`fonts/${fam!.replace(" ", "")}-${w}.woff2`)}) format("woff2")`, { weight: w! }).load()
      .then(l => { document.fonts.add(l); }))).then(() => undefined);
function useFonts() {
  const [handle] = React.useState(() => delayRender("fonts"));
  React.useEffect(() => { loadFonts().then(() => continueRender(handle), () => continueRender(handle)); }, [handle]);
}
function Fonts() { useFonts(); return null; }
function Backdrop() {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{ background: `radial-gradient(1100px 900px at ${70 + Math.sin(f / 40) * 6}% 10%, rgba(173,231,78,.15), transparent 60%), ${BG}` }}>
    <AbsoluteFill style={{ backgroundImage: "linear-gradient(rgba(255,255,255,.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.035) 1px, transparent 1px)", backgroundSize: "60px 60px", backgroundPosition: `0 ${f * 0.6}px` }} />
  </AbsoluteFill>;
}
/** Everything visible is laid out inside this box. */
function Safe({ children }: { children: React.ReactNode }) {
  return <div style={{ position: "absolute", left: SAFE.x, top: SAFE.y, width: SAFE.w, height: SAFE.h, display: "flex", flexDirection: "column" }}>{children}</div>;
}
function Brand() {
  return <div style={{ display: "flex", alignItems: "center", gap: 12, justifyContent: "center" }}>
    <Img src={staticFile("logo.png")} style={{ height: 44 }} />
    <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 36, letterSpacing: 2, color: INK }}>PROP<span style={{ color: LIME }}>PREDICTOR</span></div>
  </div>;
}
function Guides() {
  const z = (s: React.CSSProperties, label: string) => <div style={{ position: "absolute", background: "rgba(255,0,80,.28)", border: "2px dashed rgba(255,80,120,.9)", color: "#fff",
    fontFamily: BODY, fontSize: 26, fontWeight: 700, display: "flex", alignItems: "center", justifyContent: "center", textAlign: "center", ...s }}>{label}</div>;
  return <AbsoluteFill style={{ pointerEvents: "none" }}>
    {z({ left: 0, top: 0, width: 1080, height: 250 }, "Instagram: Reels header")}
    {z({ left: 0, top: 1360, width: 1080, height: 560 }, "Instagram: caption, username, audio")}
    {z({ left: 940, top: 900, width: 140, height: 460 }, "like / comment / share")}
    <div style={{ position: "absolute", left: SAFE.x, top: SAFE.y, width: SAFE.w, height: SAFE.h, border: "3px solid rgba(0,255,170,.9)" }} />
  </AbsoluteFill>;
}
function Frame({ children, guides, music }: { children: React.ReactNode; guides?: boolean; music?: string | null }) {
  return <AbsoluteFill style={{ background: BG }}>
    <Fonts />
    <Backdrop />
    {children}
    {music ? <Audio src={staticFile(music)} volume={0.6} /> : null}
    {guides ? <Guides /> : null}
  </AbsoluteFill>;
}
/** Big hook line: slams in at frame `at`. */
function Slam({ at = 0, size = 112, color = INK, children }: { at?: number; size?: number; color?: string; children: React.ReactNode }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const s = spring({ frame: f - at, fps, config: { damping: 12, stiffness: 180 } });
  return <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: size, lineHeight: 0.95, textTransform: "uppercase", color, textAlign: "center",
    transform: `scale(${1.6 - 0.6 * s})`, opacity: Math.min(1, s * 1.5) }}>{children}</div>;
}
function Sub({ at = 0, children, size = 38, color = MUTED }: { at?: number; children: React.ReactNode; size?: number; color?: string }) {
  const f = useCurrentFrame();
  const a = ease(f, at, at + 12);
  return <div style={{ fontFamily: BODY, fontWeight: 600, fontSize: size, color, textAlign: "center", opacity: a, transform: `translateY(${(1 - a) * 24}px)` }}>{children}</div>;
}
const fmt = (n: number) => Math.round(n).toLocaleString("en-US");

// ---------- 1. SimReel ----------
export type SimProps = { player: string; stat: string; statLong: string; line: number; side: "over" | "under"; projection: number;
  matchup: string; pmf: { x: number; p: number }[]; guides?: boolean; music?: string | null };
export const SIM_LEN = 15 * FPS;

export const SimReel: React.FC<SimProps> = (p) => {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const N = 10000;
  // sims land from 0.8 s to 8 s, fast at first
  const prog = interpolate(f, [24, 240], [0, 1], { ...clamp, easing: Easing.out(Easing.quad) });
  const sims = N * prog;
  const maxP = Math.max(...p.pmf.map(d => d.p));
  const lineIn = ease(f, 200, 222);
  const hit = p.pmf.filter(d => (p.side === "over" ? d.x > p.line : d.x < p.line)).reduce((s, d) => s + d.p, 0);
  const reveal = spring({ frame: f - 258, fps, config: { damping: 14 } });
  const hitCount = Math.round(hit * N * ease(f, 258, 300));
  const chartW = SAFE.w, chartH = 370, n = p.pmf.length, gap = 6, bw = (chartW - gap * (n - 1)) / n;
  const xLine = ((p.pmf.findIndex(d => d.x > p.line)) * (bw + gap)) - gap / 2;
  return <Frame guides={p.guides} music={p.music}>
    <Safe>
      <Brand />
      <div style={{ height: 26 }} />
      <Slam at={0} size={104}>{p.player}</Slam>
      <Slam at={6} size={104} color={LIME}>vs {p.line} {p.statLong}</Slam>
      <div style={{ height: 14 }} />
      <Sub at={14}>We simulated tonight {fmt(N)} times.</Sub>
      <div style={{ height: 58 }} />
      {/* chart */}
      <div style={{ position: "relative", width: chartW, height: chartH }}>
        {p.pmf.map((d, i) => {
          const jitter = (1 - prog) * 0.35 * Math.sin(f * 0.9 + i * 2.1);
          const h = Math.max(0, (d.p / maxP) * (prog + jitter * prog)) * (chartH - 60);
          const good = p.side === "over" ? d.x > p.line : d.x < p.line;
          const col = lineIn > 0.5 ? (good ? LIME : DIM) : "#64748b";
          return <div key={d.x} style={{ position: "absolute", bottom: 48, left: i * (bw + gap), width: bw, height: h, background: col, borderRadius: "4px 4px 0 0" }} />;
        })}
        {p.pmf.map((d, i) => (n <= 16 || d.x % (n <= 30 ? 2 : 5) === 0) && <div key={"l" + d.x} style={{ position: "absolute", bottom: 0, left: i * (bw + gap), width: bw, textAlign: "center",
          fontFamily: BODY, fontSize: 26, color: MUTED }}>{d.x}</div>)}
        <div style={{ position: "absolute", left: xLine - 2, bottom: 40, width: 4, height: (chartH - 50) * lineIn, background: INK }} />
        <div style={{ position: "absolute", left: xLine - 150, top: -44, width: 300, textAlign: "center", opacity: lineIn,
          fontFamily: FONT, fontWeight: 800, fontSize: 40, color: INK }}>BOOK LINE {p.line}</div>
      </div>
      <div style={{ height: 16 }} />
      <div style={{ fontFamily: BODY, fontSize: 34, color: MUTED, textAlign: "center" }}>
        simulations: <span style={{ color: INK, fontWeight: 700 }}>{fmt(sims)}</span>
      </div>
      <div style={{ height: 20 }} />
      <div style={{ opacity: reveal, transform: `scale(${0.85 + 0.15 * reveal})`, textAlign: "center" }}>
        <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 150, lineHeight: 0.9, color: LIME }}>{fmt(hitCount)}</div>
        <div style={{ fontFamily: FONT, fontWeight: 700, fontSize: 52, color: INK, textTransform: "uppercase" }}>of {fmt(N)} went {p.side}</div>
        <div style={{ height: 10 }} />
        <Sub at={290} size={32}>Our projection: {p.projection} {p.stat} · {p.matchup} tonight</Sub>
      </div>
    </Safe>
  </Frame>;
};

// ---------- 2. QuizReel ----------
export type QuizProps = { player: string; statLong: string; line: number; games: { opp: string; v: number }[];
  modelSide: "over" | "under"; modelPct: number; projection: number; matchup: string; guides?: boolean; music?: string | null };
export const QUIZ_LEN = 14 * FPS;

export const QuizReel: React.FC<QuizProps> = (p) => {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const n = p.games.length, chartW = SAFE.w, chartH = 370, gap = 12, bw = (chartW - gap * (n - 1)) / n;
  const maxV = Math.max(p.line, ...p.games.map(g => g.v)) * 1.16;   // headroom: the tallest bar's label stays inside the chart
  const yOf = (v: number) => (v / maxV) * (chartH - 70);
  const over = p.games.filter(g => g.v > p.line).length;
  const shown = (i: number) => ease(f, 40 + i * 9, 52 + i * 9);
  const allIn = 52 + (n - 1) * 9;
  // countdown 3-2-1 from 6.2 s to 9.2 s
  const cd0 = 186, revealAt = 276;
  const cd = f >= cd0 && f < revealAt ? 3 - Math.floor((f - cd0) / 30) : null;
  const cdPulse = f >= cd0 && f < revealAt ? 1 - ((f - cd0) % 30) / 30 : 0;
  const reveal = spring({ frame: f - revealAt, fps, config: { damping: 13 } });
  const askOpacity = 1 - ease(f, revealAt - 6, revealAt);
  return <Frame guides={p.guides} music={p.music}>
    <Safe>
      <Brand />
      <div style={{ height: 30 }} />
      <Slam at={0} size={120} color={LIME}>Over or under?</Slam>
      <div style={{ height: 14 }} />
      <Sub at={8} size={44} color={INK}>{p.player} · {p.statLong}</Sub>
      <Sub at={12} size={34}>Line tonight: <span style={{ color: INK, fontWeight: 700 }}>{p.line}</span> · his last {n} games:</Sub>
      <div style={{ height: 22 }} />
      <div style={{ position: "relative", width: chartW, height: chartH }}>
        {p.games.map((g, i) => {
          const a = shown(i), h = yOf(g.v) * a, isOver = g.v > p.line;
          return <React.Fragment key={i}>
            <div style={{ position: "absolute", bottom: 44, left: i * (bw + gap), width: bw, height: h, background: f > allIn + 10 ? (isOver ? LIME : DIM) : "#64748b", borderRadius: "5px 5px 0 0" }} />
            <div style={{ position: "absolute", bottom: 52 + h, left: i * (bw + gap), width: bw, textAlign: "center", fontFamily: FONT, fontWeight: 800, fontSize: 34, color: INK, opacity: a, zIndex: 2 }}><span style={{ background: BG, padding: "0 4px", borderRadius: 6 }}>{g.v}</span></div>
            <div style={{ position: "absolute", bottom: 0, left: i * (bw + gap) - 6, width: bw + 12, textAlign: "center", fontFamily: BODY, fontSize: 21, color: MUTED, opacity: a }}>{g.opp}</div>
          </React.Fragment>;
        })}
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 44 + yOf(p.line), borderTop: `4px dashed ${INK}`, opacity: ease(f, 30, 40) }} />
      </div>
      <div style={{ height: 18 }} />
      <Sub at={allIn + 10} size={36} color={INK}>Over in {over} of {n}</Sub>
      <div style={{ height: 16 }} />
      <div style={{ position: "relative", height: 240 }}>
        {/* the ask + countdown */}
        <div style={{ position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center", opacity: f >= cd0 - 12 ? askOpacity : 0 }}>
          <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 58, color: INK, textTransform: "uppercase" }}>Comment your pick</div>
          {cd != null && <div style={{ width: 130, height: 130, borderRadius: 999, border: `8px solid ${LIME}`, display: "flex", alignItems: "center", justifyContent: "center",
            fontFamily: FONT, fontWeight: 800, fontSize: 84, color: LIME, marginTop: 10, transform: `scale(${1 + cdPulse * 0.15})` }}>{cd}</div>}
        </div>
        {/* the answer */}
        <div style={{ position: "absolute", inset: 0, textAlign: "center", opacity: reveal, transform: `scale(${0.8 + 0.2 * reveal})` }}>
          <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 118, lineHeight: 0.95, color: LIME, textTransform: "uppercase" }}>Model: {p.modelSide}</div>
          <div style={{ fontFamily: BODY, fontWeight: 600, fontSize: 36, color: INK, marginTop: 12 }}>{p.modelPct}% to go {p.modelSide} · projection {p.projection}</div>
          <div style={{ fontFamily: BODY, fontSize: 30, color: MUTED, marginTop: 10 }}>{p.matchup} tonight · results tomorrow</div>
        </div>
      </div>
    </Safe>
  </Frame>;
};

// ---------- 3. RevealReel ----------
export type Call = { player: string; prop: string; actual: number; result: "win" | "loss" | "push" };
export type RevealProps = { dateLabel: string; calls: Call[]; guides?: boolean; music?: string | null };
const CALL0 = 60, CALL_GAP = 54;
export const revealLen = (n: number) => CALL0 + n * CALL_GAP + 110;

export const RevealReel: React.FC<RevealProps> = (p) => {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const wins = p.calls.filter(c => c.result === "win").length, losses = p.calls.filter(c => c.result === "loss").length;
  const end = CALL0 + p.calls.length * CALL_GAP + 10;
  const tally = spring({ frame: f - end, fps, config: { damping: 14 } });
  const rowH = 118;
  return <Frame guides={p.guides} music={p.music}>
    <Safe>
      <Brand />
      <div style={{ height: 28 }} />
      <Slam at={0} size={110}>Last night's</Slam>
      <Slam at={5} size={110} color={LIME}>{p.calls.length} calls</Slam>
      <Sub at={14} size={36}>{p.dateLabel} · let's see how they did</Sub>
      <div style={{ height: 34 }} />
      {p.calls.map((c, i) => {
        const tIn = CALL0 + i * CALL_GAP, tFlip = tIn + 30;
        const a = spring({ frame: f - tIn, fps, config: { damping: 15 } });
        const flip = ease(f, tFlip, tFlip + 10);
        const col = c.result === "win" ? LIME : c.result === "loss" ? RED : MUTED;
        return <div key={i} style={{ height: rowH - 16, marginBottom: 16, borderRadius: 18, display: "flex", alignItems: "center", padding: "0 26px",
          background: flip > 0.5 ? `${col}22` : "rgba(255,255,255,.05)", border: `3px solid ${flip > 0.5 ? col : "rgba(255,255,255,.12)"}`,
          opacity: a, transform: `translateX(${(1 - a) * -80}px)` }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 46, color: INK, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{c.player}</div>
            <div style={{ fontFamily: BODY, fontSize: 28, color: MUTED }}>{c.prop}</div>
          </div>
          <div style={{ width: 210, textAlign: "right", transform: `rotateX(${(1 - flip) * 90}deg)`, opacity: flip }}>
            <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 58, color: col, lineHeight: 1 }}>{c.result === "win" ? "✓ HIT" : c.result === "loss" ? "✗ MISS" : "PUSH"}</div>
            <div style={{ fontFamily: BODY, fontSize: 26, color: INK }}>had {c.actual}</div>
          </div>
        </div>;
      })}
      <div style={{ height: 8 }} />
      <div style={{ textAlign: "center", opacity: tally, transform: `scale(${0.85 + 0.15 * tally})` }}>
        <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 64, color: INK, textTransform: "uppercase" }}>
          <span style={{ color: LIME }}>{wins} hit</span> · <span style={{ color: RED }}>{losses} missed</span></div>
        <div style={{ fontFamily: BODY, fontSize: 30, color: MUTED }}>Every pick graded. New calls every day.</div>
      </div>
    </Safe>
  </Frame>;
};
