import React from "react";
import { AbsoluteFill, Audio, Easing, Img, Sequence, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { SPECS, type Spec } from "./specs";

export type Box = { x: number; y: number; width: number; height: number } | null;
export type Step = { img: string; caption: string; focus: Box; tap: Box };
export type Props = { tool: string; steps: Step[]; vw: number; vh: number; music: string | null };

export const FPS = 30;
export const HOOK = 66, STEP = 96, STATS = 84, OUTRO = 84;
export const duration = (n: number) => HOOK + n * STEP + STATS + OUTRO;

const LIME = "#ade74e", BG = "#0b0f14", INK = "#eceff2", MUTED = "#94a3b8";
const FONT = "'Barlow Condensed', 'Arial Narrow', sans-serif", BODY = "Inter, 'Segoe UI', sans-serif";
const PHONE_W = 720;   // 720 x 1561: the whole screenshot fits under the caption, nothing cropped

function Backdrop() {
  return <AbsoluteFill style={{ background: `radial-gradient(1200px 900px at 80% 0%, rgba(173,231,78,.16), transparent 60%), ${BG}` }}>
    <AbsoluteFill style={{ backgroundImage: "linear-gradient(rgba(255,255,255,.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.035) 1px, transparent 1px)", backgroundSize: "60px 60px" }} />
  </AbsoluteFill>;
}

function Brand({ y = 90 }: { y?: number }) {
  return <div style={{ position: "absolute", top: y, left: 0, right: 0, display: "flex", justifyContent: "center", alignItems: "center", gap: 18 }}>
    <Img src={staticFile("logo.png")} style={{ height: 64 }} />
    <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 52, letterSpacing: 2, color: INK }}>PROP<span style={{ color: LIME }}>PREDICTOR</span></div>
  </div>;
}

function Hook({ spec }: { spec: Spec }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const a = spring({ frame: f, fps, config: { damping: 14 } }), b = spring({ frame: f - 8, fps, config: { damping: 14 } });
  const out = interpolate(f, [HOOK - 8, HOOK], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", opacity: out }}>
    <Brand y={300} />
    <div style={{ textAlign: "center", fontFamily: FONT, fontWeight: 800, textTransform: "uppercase", lineHeight: 1.0, padding: "0 70px" }}>
      <div style={{ fontSize: 118, color: INK, transform: `translateY(${(1 - a) * 60}px)`, opacity: a }}>{spec.hook}</div>
      <div style={{ fontSize: 118, color: LIME, transform: `translateY(${(1 - b) * 60}px)`, opacity: b }}>{spec.hookAccent}</div>
    </div>
    <div style={{ position: "absolute", bottom: 360, fontFamily: BODY, fontSize: 40, color: MUTED, opacity: b }}>{spec.tool}</div>
  </AbsoluteFill>;
}

function StepScene({ step, vw, vh, tool }: { step: Step; vw: number; vh: number; tool: string }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const k = PHONE_W / vw, phoneH = vh * k, top = 300;
  const enter = spring({ frame: f, fps, config: { damping: 18 } });
  // highlight the focus box from ~0.9 s (no zoom: scaling inside the frame cropped the screenshot's edges)
  const hl = step.focus ? interpolate(f, [26, 44], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) }) : 0;
  const fb = step.focus && (() => { const pad = 10, x = Math.max(step.focus.x * k - pad, 6), y = Math.max(step.focus.y * k - pad, 6);
    const r = Math.min((step.focus.x + step.focus.width) * k + pad, PHONE_W - 6), b = Math.min((step.focus.y + step.focus.height) * k + pad, phoneH - 6);
    return b - y > 20 ? { x, y, w: r - x, h: b - y } : null; })();
  const fade = interpolate(f, [STEP - 8, STEP], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const cap = spring({ frame: f - 4, fps, config: { damping: 16 } });
  // tap cursor: arrives at ~1.9 s, ripple at ~2.3 s
  const t = step.tap;
  const tapIn = interpolate(f, [52, 64], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const ripple = interpolate(f, [66, 86], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ opacity: fade }}>
    <div style={{ position: "absolute", top: 110, left: 70, right: 70, textAlign: "center", fontFamily: FONT, fontWeight: 800, fontSize: 78, lineHeight: 1.02,
      textTransform: "uppercase", color: INK, transform: `translateY(${(1 - cap) * -30}px)`, opacity: cap }}>{step.caption}</div>
    <div style={{ position: "absolute", top, left: (1080 - PHONE_W) / 2, width: PHONE_W, height: phoneH, overflow: "hidden",
      borderRadius: 54, border: "3px solid #2a343e", boxShadow: "0 40px 120px rgba(0,0,0,.6), 0 0 80px rgba(173,231,78,.12)",
      transform: `translateY(${(1 - enter) * 120}px)`, opacity: enter }}>
      <div style={{ position: "absolute", inset: 0 }}>
        <Img src={staticFile(`shots/${tool}/${step.img}`)} style={{ width: PHONE_W, height: phoneH, display: "block" }} />
        {fb && <div style={{ position: "absolute", left: fb.x, top: fb.y, width: fb.w, height: fb.h, borderRadius: 18, border: `4px solid ${LIME}`,
          opacity: hl, boxShadow: `0 0 0 3000px rgba(0,0,0,${0.5 * hl}), 0 0 40px rgba(173,231,78,${0.45 * hl})` }} />}
        {t && <div style={{ position: "absolute", left: (t.x + t.width / 2) * k - 34, top: (t.y + t.height / 2) * k - 34, width: 68, height: 68 }}>
          <div style={{ position: "absolute", inset: 0, borderRadius: 99, background: "rgba(255,255,255,.85)", border: `4px solid ${LIME}`, opacity: tapIn,
            transform: `scale(${0.6 + 0.4 * tapIn})` }} />
          <div style={{ position: "absolute", inset: -40 * ripple, borderRadius: 999, border: `4px solid ${LIME}`, opacity: (1 - ripple) * tapIn }} />
        </div>}
      </div>
    </div>
  </AbsoluteFill>;
}

function Stats({ spec }: { spec: Spec }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const fade = interpolate(f, [STATS - 8, STATS], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", gap: 36, opacity: fade, flexDirection: "column" }}>
    {spec.stats.map((s, i) => { const a = spring({ frame: f - i * 7, fps, config: { damping: 15 } });
      return <div key={s.label} style={{ width: 860, padding: "34px 44px", borderRadius: 28, background: "#121821", border: "2px solid #26313b",
        transform: `translateX(${(1 - a) * 200}px)`, opacity: a }}>
        <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 120, color: LIME, lineHeight: 1 }}>{s.value}</div>
        <div style={{ fontFamily: BODY, fontSize: 40, color: "#cbd5e1", marginTop: 8 }}>{s.label}</div>
      </div>; })}
  </AbsoluteFill>;
}

function Outro({ spec }: { spec: Spec }) {
  const f = useCurrentFrame(), { fps } = useVideoConfig();
  const a = spring({ frame: f, fps, config: { damping: 14 } });
  return <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", flexDirection: "column", gap: 40 }}>
    <Brand y={420} />
    <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 104, textTransform: "uppercase", color: INK, textAlign: "center", padding: "0 80px", lineHeight: 1, opacity: a,
      transform: `scale(${0.9 + 0.1 * a})` }}>{spec.outro}</div>
    <div style={{ fontFamily: BODY, fontSize: 44, color: MUTED, opacity: a }}>Free with an account</div>
    <div style={{ marginTop: 30, padding: "26px 54px", borderRadius: 24, background: LIME, color: "#13200a", fontFamily: FONT, fontWeight: 800, fontSize: 64, opacity: a }}>theproppredictor.com</div>
  </AbsoluteFill>;
}

export const ToolVideo: React.FC<Props> = ({ tool, steps, vw, vh, music }) => {
  const spec = SPECS[tool]!;
  const s0 = HOOK, s1 = s0 + steps.length * STEP, s2 = s1 + STATS, total = s2 + OUTRO;
  return <AbsoluteFill style={{ background: BG }}>
    <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@700;800&family=Inter:wght@400;600&display=swap" rel="stylesheet" />
    <Backdrop />
    {music && <Audio src={staticFile(music)} volume={(f) => interpolate(f, [0, 15, total - 30, total], [0, 0.55, 0.55, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} />}
    <Sequence durationInFrames={HOOK}><Hook spec={spec} /></Sequence>
    {steps.map((st, i) => <Sequence key={st.img} from={s0 + i * STEP} durationInFrames={STEP}><StepScene step={st} vw={vw} vh={vh} tool={tool} /></Sequence>)}
    <Sequence from={s1} durationInFrames={STATS}><Stats spec={spec} /></Sequence>
    <Sequence from={s2} durationInFrames={OUTRO}><Outro spec={spec} /></Sequence>
  </AbsoluteFill>;
};
