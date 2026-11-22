// Render the tool-week launch videos from scripts/video_capture.py output.
//   node render.mjs [tool ...]      (default: every tool with a manifest)
// Copies data/video/<tool>/ into public/shots/<tool>/, renders out/<tool>.mp4 (1080x1920, H.264, ~20-25 s).
// Music: public/music.mp3 if present (ROYALTY-FREE only, same rule as the daily Reels).
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const capture = path.join(here, "..", "data", "video");
const tools = process.argv.slice(2).length ? process.argv.slice(2) : fs.readdirSync(capture).filter(t => fs.existsSync(path.join(capture, t, "manifest.json")));
const music = fs.existsSync(path.join(here, "public", "music.mp3")) ? "music.mp3" : null;

const chrome = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"].find(p => fs.existsSync(p)) ?? null;
// copy the screenshots BEFORE bundling: the bundle snapshots public/
for (const tool of tools) {
  const man = JSON.parse(fs.readFileSync(path.join(capture, tool, "manifest.json"), "utf8"));
  const dst = path.join(here, "public", "shots", tool);
  fs.rmSync(dst, { recursive: true, force: true });
  fs.mkdirSync(dst, { recursive: true });
  for (const s of man.steps) fs.copyFileSync(path.join(capture, tool, s.img), path.join(dst, s.img));
}
const serveUrl = await bundle({ entryPoint: path.join(here, "src", "index.ts") });
fs.mkdirSync(path.join(here, "out"), { recursive: true });
for (const tool of tools) {
  const man = JSON.parse(fs.readFileSync(path.join(capture, tool, "manifest.json"), "utf8"));
  const inputProps = { tool, steps: man.steps, vw: man.viewport.w, vh: man.viewport.h, music };
  const comp = await selectComposition({ serveUrl, id: "ToolVideo", inputProps, browserExecutable: chrome });
  const out = path.join(here, "out", `${tool}.mp4`);
  await renderMedia({ composition: comp, serveUrl, codec: "h264", outputLocation: out, inputProps, crf: 18, browserExecutable: chrome });
  console.log(`rendered ${out} (${(comp.durationInFrames / comp.fps).toFixed(1)} s)`);
}
