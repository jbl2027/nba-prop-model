// Daily Reels: render one format from a props JSON.  node render_daily.mjs <SimReel|QuizReel|RevealReel> <props.json> <out.mp4> [--stills]
// --stills also writes out/<name>_safe_<frame>.png with Instagram's UI zones drawn on top (guides), for checking the safe area.
import { bundle } from "@remotion/bundler";
import { renderMedia, renderStill, selectComposition } from "@remotion/renderer";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const [id, propsFile, out, flag] = process.argv.slice(2);
const props = JSON.parse(fs.readFileSync(propsFile, "utf8"));
const chrome = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"].find(p => fs.existsSync(p)) ?? null;
const serveUrl = await bundle({ entryPoint: path.join(here, "src", "index.ts") });
const comp = await selectComposition({ serveUrl, id, inputProps: props, browserExecutable: chrome });
fs.mkdirSync(path.dirname(out), { recursive: true });
await renderMedia({ composition: comp, serveUrl, codec: "h264", outputLocation: out, inputProps: props, crf: 18, browserExecutable: chrome });
console.log(`rendered ${out} (${(comp.durationInFrames / comp.fps).toFixed(1)} s)`);
if (flag === "--stills") {
  const base = out.replace(/\.mp4$/, "");
  for (const frame of [12, Math.round(comp.durationInFrames * 0.45), comp.durationInFrames - 5]) {
    const g = { ...props, guides: true };
    const c2 = await selectComposition({ serveUrl, id, inputProps: g, browserExecutable: chrome });
    await renderStill({ composition: c2, serveUrl, output: `${base}_safe_${frame}.png`, inputProps: g, frame, browserExecutable: chrome });
  }
  console.log("stills done");
}
