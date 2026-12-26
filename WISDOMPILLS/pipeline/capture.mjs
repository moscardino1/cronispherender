#!/usr/bin/env node
/**
 * Zero-dependency headless Chrome CDP renderer (Node 23 native WebSocket + fetch).
 * Steps window.__setTime(i / fps) deterministically and pipes PNG frames directly into ffmpeg.
 *
 * Usage:
 *   node capture.mjs <scenes.html> <audio_mix.wav> <output.mp4> <cover.png> <fps> <width> <height> <render_meta.json> [cover_sec]
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [
  htmlPath,
  audioPath,
  outMp4,
  outCover,
  fpsArg = "30",
  widthArg = "1080",
  heightArg = "1920",
  metaOutPath = "",
  coverSecArg = "0.1",
] = process.argv.slice(2);

if (!htmlPath || !audioPath || !outMp4 || !outCover) {
  console.error("Usage: node capture.mjs <htmlPath> <audioPath> <outMp4> <outCover> [fps] [width] [height] [metaOut] [coverSec]");
  process.exit(1);
}

const FPS = Number(fpsArg);
const WIDTH = Number(widthArg);
const HEIGHT = Number(heightArg);
const COVER_SEC = Math.max(0, Number(coverSecArg) || 0);
const COVER_FRAMES = COVER_SEC > 0 ? Math.max(1, Math.round(FPS * COVER_SEC)) : 0;

const CHROME_CANDIDATES = [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
];
const chromeBin = CHROME_CANDIDATES.find((p) => fs.existsSync(p));
if (!chromeBin) {
  throw new Error("No Chromium-based browser found.");
}

const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "reel-chrome-"));
const debugPort = 9200 + Math.floor(Math.random() * 600);

const chrome = spawn(
  chromeBin,
  [
    "--headless=new",
    `--remote-debugging-port=${debugPort}`,
    `--user-data-dir=${userDataDir}`,
    "--no-first-run",
    "--no-default-browser-check",
    "--no-sandbox",
    "--disable-gpu-sandbox",
    "--disable-dev-shm-usage",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    `--window-size=${WIDTH},${HEIGHT}`,
    "--force-device-scale-factor=1",
    "--enable-unsafe-swiftshader",
    "--hide-scrollbars",
    "about:blank",
  ],
  { stdio: ["ignore", "ignore", "pipe"] }
);

let chromeStderr = "";
chrome.stderr.on("data", (d) => (chromeStderr += d.toString()));

async function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitForEndpoint(url, timeoutMs = 15000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(url);
      if (r.ok) return await r.json();
    } catch {}
    await sleep(150);
  }
  throw new Error(`Timed out waiting for Chrome DevTools at ${url}. Stderr: ${chromeStderr}`);
}

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
  }
  async open() {
    await new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", (evt) => {
      const msg = JSON.parse(evt.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method && this.listeners.has(msg.method)) {
        for (const fn of this.listeners.get(msg.method)) fn(msg.params);
      }
    });
  }
  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  once(method) {
    return new Promise((resolve) => {
      const arr = this.listeners.get(method) || [];
      const wrap = (p) => {
        this.listeners.set(method, (this.listeners.get(method) || []).filter((f) => f !== wrap));
        resolve(p);
      };
      arr.push(wrap);
      this.listeners.set(method, arr);
    });
  }
  close() {
    this.ws.close();
  }
}

async function run() {
  const tStart = Date.now();
  const targets = await waitForEndpoint(`http://127.0.0.1:${debugPort}/json/list`);
  const pageTarget = targets.find((t) => t.type === "page") || targets[0];
  const client = new CDPClient(pageTarget.webSocketDebuggerUrl);
  await client.open();

  await client.send("Page.enable");
  await client.send("Runtime.enable");
  await client.send("Emulation.setDeviceMetricsOverride", {
    width: WIDTH,
    height: HEIGHT,
    deviceScaleFactor: 1,
    mobile: false,
  });

  // Hide interactive preview UI cleanly
  await client.send("Page.addScriptToEvaluateOnNewDocument", {
    source: `document.addEventListener("DOMContentLoaded", () => document.body.classList.add("headless"));`,
  });

  const fileUrl = pathToFileURL(path.resolve(htmlPath)).href;
  const loaded = client.once("Page.loadEventFired");
  await client.send("Page.navigate", { url: fileUrl });
  await loaded;
  await client.send("Runtime.evaluate", {
    expression: `document.fonts.ready.then(() => { document.body.classList.add("headless"); return true; })`,
    awaitPromise: true,
  });
  await sleep(120);

  const durRes = await client.send("Runtime.evaluate", {
    expression: "window.__TOTAL_DURATION__",
    returnByValue: true,
  });
  const duration = Number(durRes.result.value);
  const frameCount = Math.ceil(duration * FPS);

  // 1) Capture crisp Cronisphere crop-safe cover poster (PNG for standalone, JPEG q=94 for frame-0 embed)
  await client.send("Runtime.evaluate", {
    expression: "window.__setCoverMode(true);",
  });
  await sleep(50);
  const coverShot = await client.send("Page.captureScreenshot", { format: "png" });
  fs.writeFileSync(outCover, Buffer.from(coverShot.data, "base64"));
  const coverPipeBuf = COVER_FRAMES > 0
    ? Buffer.from((await client.send("Page.captureScreenshot", { format: "jpeg", quality: 94 })).data, "base64")
    : null;

  await client.send("Runtime.evaluate", {
    expression: "window.__setCoverMode(false);",
  });

  // 2) Pipe frames straight into ffmpeg -> H.264/AAC Instagram Reel MP4
  const ffmpegArgs = [
    "-y",
    "-v",
    "error",
    "-f",
    "image2pipe",
    "-vcodec",
    "mjpeg",
    "-framerate",
    String(FPS),
    "-i",
    "-",
    "-i",
    path.resolve(audioPath),
    "-c:v",
    "libx264",
    "-preset",
    "medium",
    "-crf",
    "19",
    "-pix_fmt",
    "yuv420p",
    "-c:a",
    "aac",
    "-b:a",
    "192k",
    "-shortest",
    "-movflags",
    "+faststart",
    path.resolve(outMp4),
  ];

  const ff = spawn("ffmpeg", ffmpegArgs, { stdio: ["pipe", "inherit", "pipe"] });
  let ffStderr = "";
  ff.stderr.on("data", (d) => (ffStderr += d.toString()));

  for (let i = 0; i < frameCount; i++) {
    let buf;
    if (i < COVER_FRAMES && coverPipeBuf) {
      // Embed cover as opening frame(s) so Instagram auto-picks it with zero audio shift
      buf = coverPipeBuf;
    } else {
      const t = i / FPS;
      await client.send("Runtime.evaluate", {
        expression: `window.__setTime(${t.toFixed(5)});`,
      });
      const shot = await client.send("Page.captureScreenshot", { format: "jpeg", quality: 94 });
      buf = Buffer.from(shot.data, "base64");
    }
    const ok = ff.stdin.write(buf);
    if (!ok) {
      await new Promise((r) => ff.stdin.once("drain", r));
    }
    if ((i + 1) % 120 === 0 || i === frameCount - 1) {
      process.stdout.write(`  rendered ${i + 1}/${frameCount} frames (${((i + 1) / frameCount * 100).toFixed(0)}%)\n`);
    }
  }

  ff.stdin.end();
  const ffExit = await new Promise((resolve) => ff.on("close", resolve));
  if (ffExit !== 0) {
    throw new Error(`ffmpeg exited with code ${ffExit}: ${ffStderr}`);
  }

  client.close();
  const elapsedSec = Number(((Date.now() - tStart) / 1000).toFixed(2));
  const meta = {
    chrome_bin: chromeBin,
    width: WIDTH,
    height: HEIGHT,
    fps: FPS,
    duration_sec: duration,
    frame_count: frameCount,
    embed_cover_frames: COVER_FRAMES,
    embed_cover_sec: COVER_SEC,
    render_elapsed_sec: elapsedSec,
    ffmpeg_cmd: `ffmpeg ${ffmpegArgs.join(" ")}`,
    output_mp4: path.basename(outMp4),
    cover_png: path.basename(outCover),
  };
  if (metaOutPath) {
    fs.writeFileSync(metaOutPath, JSON.stringify(meta, null, 2));
  }
  console.log(`Capture complete: ${frameCount} frames in ${elapsedSec}s`);
}

try {
  await run();
} finally {
  chrome.kill("SIGKILL");
  try {
    fs.rmSync(userDataDir, { recursive: true, force: true });
  } catch {}
}
