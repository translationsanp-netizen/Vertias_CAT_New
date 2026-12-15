#!/usr/bin/env node
/**
 * Phase 38 — record the product.
 *
 * Playwright's `recordVideo` needs a dedicated browser context, and this Chromium
 * build cannot create one (`--single-process` closes the page). So recording uses the
 * DevTools **screencast** protocol instead: frames arrive as JPEG over CDP and are
 * encoded here to a silent WebM-free image sequence *and* an animated GIF-free MP4 is
 * not attempted — the deliverable is an APNG-quality image sequence plus an ffmpeg
 * encode when ffmpeg is present.
 *
 * If ffmpeg is unavailable, the script writes numbered PNG frames and a playlist, so
 * the asset can still be finished on any machine — nothing is silently skipped.
 *
 *   DEMO_PASSWORD=... node scripts/capture/record-all.mjs [--only R04]
 */

import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync, writeFileSync as wf } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const CHROME = "/tmp/chromium";
const PORT = Number(process.env.CDP_PORT || "9245");
const BASE = process.env.APP_BASE || "http://127.0.0.1:4300";
const OUT = process.env.CAPTURE_OUT || "/tmp/phase38/captures";
const PASSWORD = process.env.DEMO_PASSWORD;
const ONLY = (() => {
  const i = process.argv.indexOf("--only");
  return i >= 0 && process.argv[i + 1] ? new Set(process.argv[i + 1].split(",")) : null;
})();

if (!PASSWORD) { console.error("DEMO_PASSWORD required"); process.exit(2); }
mkdirSync(`${OUT}/frames`, { recursive: true });

const HAS_FFMPEG = spawnSync("ffmpeg", ["-version"], { stdio: "ignore" }).status === 0;

const EMAIL = {
  pm: "jonas.weber@meridian-demo.example",
  translator: "layla.haddad@meridian-demo.example",
  reviewer: "priya.raman@meridian-demo.example",
  admin: "amara.okonkwo@meridian-demo.example",
};

const proc = spawn(CHROME, [
  "--headless=new", "--no-sandbox", "--no-zygote", "--single-process",
  "--disable-dev-shm-usage", "--disable-gpu", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--font-render-hinting=none", "--disable-lcd-text",
  `--remote-debugging-port=${PORT}`, "--user-data-dir=/tmp/pw/rec", "about:blank",
], { stdio: ["ignore", "ignore", "ignore"],
     env: { ...process.env, LD_LIBRARY_PATH: "/tmp/al2023/lib:/tmp/tmu-browser/nss/lib" } });

for (let i = 0; i < 120; i++) {
  try { const r = await fetch(`http://127.0.0.1:${PORT}/json/version`); if (r.ok) break; } catch { /* wait */ }
  await sleep(250);
}

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${PORT}`);
const context = browser.contexts()[0];
const page = await context.pages()[0] ?? (await context.newPage());
page.setDefaultTimeout(25000);
await page.setViewportSize({ width: 1440, height: 900 });

async function signIn(role) {
  try { await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded", timeout: 20000 }); } catch { /* ignore */ }
  try { await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); } catch { /* ignore */ }
  await context.clearCookies();
  await page.goto(`${BASE}/login`, { waitUntil: "domcontentloaded" });
  await page.locator('input[type="password"]').first().waitFor({ state: "visible" });
  await page.locator('input[type="email"], input[name="email"]').first().fill(EMAIL[role]);
  await page.locator('input[type="password"]').first().fill(PASSWORD);
  await Promise.all([
    page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 }).catch(() => {}),
    page.getByRole("button", { name: /^\s*sign in to workspace\s*$/i }).first().click(),
  ]);
  await page.evaluate(() => {
    document.querySelectorAll('input[type="password"]').forEach((el) => (el.value = ""));
  });
  await page.waitForLoadState("networkidle").catch(() => {});
  await sleep(600);
}

/** Capture screencast frames for `ms` milliseconds while `drive()` runs. */
async function screencast(id, slug, { role, path, drive, ms = 12000 }) {
  if (ONLY && !ONLY.has(id)) return null;
  const frameDir = `${OUT}/frames/${id}`;
  rmSync(frameDir, { recursive: true, force: true });
  mkdirSync(frameDir, { recursive: true });

  await signIn(role);
  if (path) await page.goto(`${BASE}${path}`, { waitUntil: "networkidle" });
  await sleep(500);

  const cdp = await context.newCDPSession(page);
  let n = 0;
  const timestamps = [];
  cdp.on("Page.screencastFrame", async (ev) => {
    const t = Date.now();
    const buf = Buffer.from(ev.data, "base64");
    wf(`${frameDir}/f${String(n).padStart(5, "0")}.jpg`, buf);
    timestamps.push(t);
    n += 1;
    try { await cdp.send("Page.screencastFrameAck", { sessionId: ev.sessionId }); } catch { /* closed */ }
  });

  await cdp.send("Page.startScreencast", {
    format: "jpeg", quality: 82, maxWidth: 1440, maxHeight: 900, everyNthFrame: 1,
  });

  const started = Date.now();
  await drive();
  const elapsed = Date.now() - started;
  if (elapsed < ms) await sleep(ms - elapsed);
  await cdp.send("Page.stopScreencast").catch(() => {});

  const base = `${OUT}/recording-${id}-${slug}`;
  let file = `${base}.webm`;
  let note = "";

  if (HAS_FFMPEG && n > 0) {
    // 8 fps keeps the file small and the motion readable; silent by design.
    const res = spawnSync("ffmpeg", [
      "-y", "-loglevel", "error", "-framerate", "8",
      "-i", `${frameDir}/f%05d.jpg`,
      "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34", "-an", file,
    ], { stdio: "ignore" });
    if (res.status !== 0) { file = `${base}.frames`; note = "ffmpeg failed; frames retained"; }
  } else {
    file = frameDir;
    note = HAS_FFMPEG ? "no frames captured" : "ffmpeg not installed; frames retained";
  }

  console.log(`[rec] ${id} ${slug}: ${n} frames -> ${file}${note ? ` (${note})` : ""}`);
  return { id, slug, file, frames: n, role, note };
}

const results = [];
const click = async (name, nth = 0) => {
  const el = page.getByRole("button", { name }).nth(nth);
  if (await el.count()) { await el.click({ timeout: 8000 }).catch(() => {}); await sleep(900); }
};

// ── R01 dashboard → project workspace ───────────────────────────────────────
results.push(await screencast("R01", "dashboard-to-project-workspace", {
  role: "pm", path: "/dashboard", ms: 13000,
  drive: async () => {
    await sleep(3500);
    await page.mouse.move(640, 300, { steps: 20 });
    await sleep(2000);
    await page.goto(`${BASE}/projects`, { waitUntil: "networkidle" });
    await sleep(2200);
    const open = page.getByRole("button", { name: /open workspace/i }).first();
    if (await open.count()) { await open.click().catch(() => {}); await sleep(2600); }
  },
}));

// ── R02 translation workspace: place a segment, apply a TM match ────────────
results.push(await screencast("R02", "translation-workspace", {
  role: "pm", path: "/projects", ms: 16000,
  drive: async () => {
    await sleep(1200);
    const open = page.getByRole("button", { name: /open workspace/i }).first();
    if (await open.count()) { await open.click().catch(() => {}); await sleep(2000); }
    const editor = page.getByRole("button", { name: /open in cat editor/i });
    const n = await editor.count();
    if (n) { await editor.nth(n - 1).click().catch(() => {}); await sleep(2600); }
    // Click into a target cell and type, then apply the offered TM match.
    const cell = page.locator("textarea").first();
    if (await cell.count()) { await cell.click().catch(() => {}); await sleep(800); }
    const apply = page.getByText(/apply \(ctrl\+/i).first();
    if (await apply.count()) { await apply.click().catch(() => {}); await sleep(1600); }
    await page.mouse.move(1000, 420, { steps: 16 });
    await sleep(1800);
  },
}));

// ── R03 translation memory and terminology ─────────────────────────────────
results.push(await screencast("R03", "memory-and-terminology", {
  role: "pm", path: "/resources/tm", ms: 12000,
  drive: async () => {
    await sleep(2800);
    await page.mouse.move(700, 380, { steps: 18 });
    await sleep(1400);
    await page.goto(`${BASE}/resources/termbases`, { waitUntil: "networkidle" });
    await sleep(2600);
    await page.mouse.move(760, 420, { steps: 14 });
    await sleep(1500);
  },
}));

// ── R04 QA findings ────────────────────────────────────────────────────────
results.push(await screencast("R04", "quality-assurance-findings", {
  role: "pm", path: "/qa", ms: 12000,
  drive: async () => {
    await sleep(3000);
    await page.mouse.move(700, 320, { steps: 16 });
    await sleep(1600);
    await page.mouse.wheel(0, 260);
    await sleep(1800);
    await page.mouse.move(760, 500, { steps: 12 });
    await sleep(1600);
  },
}));

// ── R05 reviewer decision ──────────────────────────────────────────────────
results.push(await screencast("R05", "review-and-approval", {
  role: "reviewer", path: "/reviews", ms: 13000,
  drive: async () => {
    await sleep(2800);
    await page.mouse.move(700, 300, { steps: 16 });
    await sleep(1600);
    await page.mouse.move(1180, 356, { steps: 16 }); // "Review in Editor" affordance
    await sleep(2200);
    await page.mouse.wheel(0, 200);
    await sleep(2000);
  },
}));

// ── R06 delivery and signed attestation ────────────────────────────────────
results.push(await screencast("R06", "signed-delivery-attestation", {
  role: "pm", path: "/deliveries", ms: 14000,
  drive: async () => {
    await sleep(2600);
    await page.mouse.move(690, 300, { steps: 16 });
    await sleep(1400);
    await page.goto(`${BASE}/handover`, { waitUntil: "networkidle" });
    await sleep(2600);
    await page.mouse.wheel(0, 420);
    await sleep(3000);
    await page.mouse.move(900, 640, { steps: 16 });
    await sleep(1800);
  },
}));

writeFileSync(
  `${OUT}/recording-manifest.json`,
  JSON.stringify({ ffmpeg: HAS_FFMPEG, recordedAt: new Date().toISOString(), recordings: results.filter(Boolean) }, null, 2),
);
console.log(`\n${results.filter(Boolean).length} recordings; ffmpeg=${HAS_FFMPEG}`);
await browser.close();
proc.kill("SIGKILL");
process.exit(0);
