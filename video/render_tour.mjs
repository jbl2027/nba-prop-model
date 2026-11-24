// Render the landscape site tour (pinned X video) from scripts/video_tour.py output.
//   node render_tour.mjs        -> out/tour.mp4 (1920x1080, H.264). Music: public/music.mp3 if present (ROYALTY-FREE only).
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition, renderStill } from "@remotion/renderer";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = path.join(here, "..", "data", "video", "tour");
const man = JSON.parse(fs.readFileSync(path.join(src, "manifest.json"), "utf8"));
const dst = path.join(here, "public", "shots", "tour");
fs.rmSync(dst, { recursive: true, force: true });
fs.mkdirSync(dst, { recursive: true });
for (const s of man.scenes) fs.copyFileSync(path.join(src, s.img), path.join(dst, s.img));
const music = fs.existsSync(path.join(here, "public", "music.mp3")) ? "music.mp3" : null;
const chrome = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"].find(p => fs.existsSync(p)) ?? null;
const serveUrl = await bundle({ entryPoint: path.join(here, "src", "index.ts") });
const inputProps = { scenes: man.scenes, vw: man.viewport.w, vh: man.viewport.h, music };
const comp = await selectComposition({ serveUrl, id: "TourVideo", inputProps, browserExecutable: chrome });
fs.mkdirSync(path.join(here, "out"), { recursive: true });
const stills = (process.env.STILLS ?? "").split(",").filter(Boolean).map(Number);
if (stills.length) {
  for (const fr of stills) await renderStill({ composition: comp, serveUrl, frame: fr, output: path.join(here, "out", `tour_${fr}.png`), inputProps, browserExecutable: chrome });
  console.log("stills done");
} else {
  const out = path.join(here, "out", "tour.mp4");
  await renderMedia({ composition: comp, serveUrl, codec: "h264", outputLocation: out, inputProps, crf: 18, browserExecutable: chrome, concurrency: Number(process.env.CONCURRENCY ?? 2) });
  console.log(`rendered ${out} (${(comp.durationInFrames / comp.fps).toFixed(1)} s)`);
}
