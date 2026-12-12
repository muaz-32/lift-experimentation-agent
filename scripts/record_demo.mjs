// Record the README / portfolio media from the website with headless Chrome (no npm packages).
//
//   python3 site/build.py && python3 -m http.server 8766 --directory site/dist &
//   node scripts/record_demo.mjs [http://localhost:8766]
//
// Writes media/frames/*.png, media/shot-*.png, then assembles media/lift-demo.gif with ImageMagick.
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const BASE = process.argv[2] || "http://localhost:8766";
const OUT = new URL("../media/", import.meta.url).pathname;
const FRAMES = join(OUT, "frames");
const W = 1280, H = 800;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---- Chrome over the DevTools protocol ----
const profile = mkdtempSync(join(tmpdir(), "lift-rec-"));
const chrome = spawn("google-chrome", ["--headless=new", "--remote-debugging-port=9333", "--hide-scrollbars",
  "--no-first-run", "--no-default-browser-check", `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
let ws;
for (let i = 0; i < 50 && !ws; i++) {
  try {
    const list = await (await fetch("http://127.0.0.1:9333/json/list")).json();
    const page = list.find((t) => t.type === "page");
    if (page) ws = new WebSocket(page.webSocketDebuggerUrl);
  } catch { await sleep(200); }
}
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener("message", (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
});
const send = (method, params = {}) => new Promise((res, rej) => {
  const i = ++id; pending.set(i, (m) => (m.error ? rej(new Error(method + ": " + m.error.message)) : res(m.result)));
  ws.send(JSON.stringify({ id: i, method, params }));
});
const evaluate = async (expr) => (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.value;

async function setup({ width = W, height = H, scale = 1, mobile = false, dark = false } = {}) {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: scale, mobile });
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: dark ? "dark" : "light" }] });
}
async function open(path) {
  await send("Page.navigate", { url: BASE + path });
  await sleep(600);
  await evaluate("document.fonts.ready.then(() => true)");
  await evaluate("localStorage.removeItem('color-scheme'); document.querySelector('meta[name=color-scheme]').content = 'light dark'; true");
  await sleep(500);
}
async function shot(file, clip) {
  const { data } = await send("Page.captureScreenshot", { format: "png", ...(clip ? { clip: { ...clip, scale: 1 } } : {}) });
  writeFileSync(file, Buffer.from(data, "base64"));
}

// ---- the GIF ----
let n = 0;
const frame = async () => { await sleep(40); await shot(join(FRAMES, `f${String(n++).padStart(4, "0")}.png`)); };
const hold = async (k) => { for (let i = 0; i < k; i++) await frame(); };
const y = () => evaluate("scrollY");
const topOf = (sel, off = 84) => evaluate(`Math.max(0, document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect().top + scrollY - ${off})`);
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
async function scrollTo(target, k = 16) {
  const from = await y();
  for (let i = 1; i <= k; i++) { await evaluate(`scrollTo(0, ${from + (target - from) * ease(i / k)})`); await frame(); }
}
async function move(x, yy) { await send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y: yy }); }
async function sweepChart(k) {
  const r = await evaluate("(() => { const b = document.querySelector('#chart svg').getBoundingClientRect(); return [b.left, b.top, b.width, b.height]; })()");
  const [L, T, Wd, Ht] = r;
  for (let i = 0; i <= k; i++) { await move(L + 60 + (Wd - 220) * ease(i / k), T + Ht * 0.55); await frame(); }
}
async function click(sel) {
  const [x, yy] = await evaluate(`(() => { const b = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()`);
  for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", { type, x, y: yy, button: "left", clickCount: 1 });
}

rmSync(OUT, { recursive: true, force: true });
mkdirSync(FRAMES, { recursive: true });
await send("Page.enable");
await setup();
await open("/");
await move(5, 5);
await hold(14);                                        // hero
await scrollTo(await topOf(".stage", 70), 11); await hold(22);   // the weekly brief
await scrollTo(await topOf(".proof", 140), 9); await hold(14);  // proof strip
await scrollTo(await topOf("#features"), 9); await hold(16);    // features
await scrollTo(await topOf("#results .chart-card", 76), 11);    // season chart
await sweepChart(26); await hold(8); await move(5, 5);
await scrollTo(await topOf("#compare"), 10); await hold(20);     // lift vs chat
await scrollTo(0, 10);
await click(".theme-btn"); await sleep(300); await hold(14);     // dark mode
await scrollTo(await topOf("#results .chart-card", 76), 11);
await sweepChart(14); await hold(16);

// ---- still screenshots for the README ----
await move(5, 5);
await setup({ width: 1440, height: 900, scale: 2 });
await open("/"); await shot(join(OUT, "shot-home-light.png"));
await setup({ width: 1440, height: 900, scale: 2, dark: true });
await open("/season/");
await evaluate(`scrollTo(0, ${await topOf(".chart-card", 90)})`); await sleep(400);
await shot(join(OUT, "shot-season-dark.png"));
await open("/benchmark/");
await evaluate(`scrollTo(0, ${await topOf(".grid-2", 90)})`); await sleep(400);
await shot(join(OUT, "shot-benchmark-dark.png"));
for (const [name, path, dark] of [["phone-home", "/", false], ["phone-brief", "/", true], ["phone-chart", "/season/", true]]) {
  await setup({ width: 390, height: 844, scale: 2, mobile: true, dark });
  await open(path);
  if (name === "phone-brief") { await evaluate(`scrollTo(0, ${await topOf(".stage", 72)})`); await sleep(400); }
  if (name === "phone-chart") { await evaluate(`scrollTo(0, ${await topOf(".chart-card", 72)})`); await sleep(600); }
  await shot(join(OUT, `shot-${name}.png`));
}
ws.close(); chrome.kill();
rmSync(profile, { recursive: true, force: true });

// ---- assemble ----
execFileSync("magick", ["-delay", "8", "-loop", "0", join(FRAMES, "f*.png"), "-resize", "880x",
  "-dither", "None", "-colors", "128", "-layers", "OptimizePlus", join(OUT, "lift-demo.gif")], { stdio: "inherit" });
execFileSync("magick", [join(OUT, "shot-phone-home.png"), join(OUT, "shot-phone-brief.png"), join(OUT, "shot-phone-chart.png"),
  "-resize", "x1200", "-bordercolor", "none", "-border", "24", "+append", join(OUT, "shot-phones.png")], { stdio: "inherit" });
rmSync(FRAMES, { recursive: true, force: true });
for (const f of ["shot-phone-home.png", "shot-phone-brief.png", "shot-phone-chart.png"]) rmSync(join(OUT, f));
console.log(`Recorded ${n} frames into ${OUT}`);
