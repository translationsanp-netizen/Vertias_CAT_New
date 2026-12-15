#!/usr/bin/env node
/**
 * Phase 39 — Stage 1 evidence captures.
 *
 * Two states that the Phase 38 set did not cover, both reachable and neither staged:
 *
 *   E01  A delivery whose workspace has NO signing authority. The recipient-facing block must
 *        read "this delivery was not signed" rather than showing a signature. Served by a second
 *        backend on :8001 started without attestation keys.
 *
 *   E02  The 409 refusal. The UI deliberately hides edit affordances on immutable packages, so the
 *        reachable refusal is at document level: open the CAT editor on an acknowledged document and
 *        attempt an edit. The platform must refuse with DELIVERY_IMMUTABLE_STATE and name the
 *        recovery path.
 *
 * Nothing here fabricates a state: if a refusal does not appear, the script records the failure and
 * exits non-zero rather than screenshotting a success.
 *
 *   DEMO_PASSWORD=... node scripts/capture/capture-evidence.mjs
 */

import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const CHROME = "/tmp/chromium";
const PORT = Number(process.env.CDP_PORT || "9247");
const BASE = process.env.APP_BASE || "http://127.0.0.1:4300";
const NOKEY_API = process.env.NOKEY_API || "http://127.0.0.1:8001";
const OUT = process.env.CAPTURE_OUT || "/tmp/phase38/evidence";
const PASSWORD = process.env.DEMO_PASSWORD;
if (!PASSWORD) { console.error("DEMO_PASSWORD required"); process.exit(2); }
mkdirSync(OUT, { recursive: true });

const EMAIL = {
  pm: "jonas.weber@meridian-demo.example",
  reviewer: "priya.raman@meridian-demo.example",
};

const proc = spawn(CHROME, [
  "--headless=new", "--no-sandbox", "--no-zygote", "--single-process",
  "--disable-dev-shm-usage", "--disable-gpu", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--font-render-hinting=none", "--disable-lcd-text",
  `--remote-debugging-port=${PORT}`, "--user-data-dir=/tmp/pw/evidence", "about:blank",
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

const results = [];
const log = (...a) => console.log(...a);

async function signIn(role, base = BASE) {
  try { await page.goto(`${base}/`, { waitUntil: "domcontentloaded", timeout: 20000 }); } catch { /* ignore */ }
  try { await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); } catch { /* ignore */ }
  await context.clearCookies();
  await page.goto(`${base}/login`, { waitUntil: "domcontentloaded" });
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

/** Point the SPA at the no-key backend for the evidence capture, then restore. */
async function useApiBase(url) {
  await page.evaluate((u) => {
    // The client reads its base from Vite's env at build time and falls back to same-origin.
    // The served bundle talks to :4300, which proxies to :8000. For the no-key state we route
    // through a proxy that rewrites to :8001 instead; see scripts/capture/serve-evidence.mjs.
    window.__VC_FORCE_API_BASE__ = u;
  }, url);
}

// ── E01: no signing authority ────────────────────────────────────────────────
async function captureE01() {
  // A session is per-origin: signing in on :4300 leaves :4301 unauthenticated, so the keyless
  // host must authenticate against its own proxy. That is the whole reason this is a second origin.
  const nokey = process.env.NOKEY_UI || "http://127.0.0.1:4301";
  await signIn("pm", nokey);
  await page.goto(`${nokey}/handover`, { waitUntil: "networkidle" }).catch(() => {});
  await sleep(2500);
  // Scroll the signed-delivery block into view rather than blind-scrolling: the attestation sits
  // below the verification checklist and the deliverable table.
  const marker = page.getByText(/signed delivery attestation/i).first();
  if (await marker.count()) {
    await marker.scrollIntoViewIfNeeded().catch(() => {});
    await sleep(600);
    await page.mouse.wheel(0, -120);
  } else {
    for (let i = 0; i < 6; i++) { await page.mouse.wheel(0, 400); await sleep(350); }
  }
  await sleep(1400);
  const text = await page.evaluate(() => document.body.innerText);
  // The product's own words for this state, not a paraphrase of them.
  const hasNoAuthority = /signature unavailable|no delivery signing authority|this delivery is unsigned/i.test(text);
  const file = `${OUT}/evidence-E01-no-signing-authority.png`;
  await page.screenshot({ path: file });
  log(`[E01] no-signing-authority: ${hasNoAuthority ? "text present" : "TEXT NOT FOUND"} -> ${file}`);
  results.push({ id: "E01", file, ok: hasNoAuthority, gate: "body mentions not-signed/unauthenticated" });
  return hasNoAuthority;
}

// ── E02: the 409 refusal at document level ──────────────────────────────────
async function captureE02() {
  await signIn("pm");
  await page.goto(`${BASE}/projects`, { waitUntil: "networkidle" });
  await sleep(1200);
  const open = page.getByRole("button", { name: /open workspace/i }).first();
  if (await open.count()) { await open.click().catch(() => {}); await sleep(2000); }
  // Open the document that is delivered/acknowledged (Tender Notice).
  const editor = page.getByRole("button", { name: /open in cat editor/i });
  const n = await editor.count();
  if (!n) { log("[E02] no editor entry point"); results.push({ id: "E02", ok: false, gate: "editor entry" }); return false; }
  await editor.nth(n - 1).click().catch(() => {});
  await sleep(2600);

  // Attempt an edit in the first target cell.
  const cell = page.locator("textarea").first();
  if (await cell.count()) {
    await cell.click().catch(() => {});
    await sleep(600);
    await cell.press("End").catch(() => {});
    await cell.type("X", { delay: 60 }).catch(() => {});
    const save = page.getByRole("button", { name: /save draft|confirm & next/i }).first();
    if (await save.count()) { await save.click().catch(() => {}); }
    await sleep(2500);
  }

  const body = await page.evaluate(() => document.body.innerText);
  const refused = /locked against silent edits|reopen the document|delivery_immutable|reopen for revision/i.test(body);
  const file = `${OUT}/evidence-E02-immutability-refusal.png`;
  await page.screenshot({ path: file });
  log(`[E02] immutability refusal: ${refused ? "present" : "NOT PRESENT"} -> ${file}`);
  results.push({ id: "E02", file, ok: refused, gate: "body mentions locked-against-edits / reopen" });
  return refused;
}

let e01 = false, e02 = false;
try { e01 = await captureE01(); } catch (e) { log("[E01] error:", e.message); }
try { e02 = await captureE02(); } catch (e) { log("[E02] error:", e.message); }

writeFileSync(`${OUT}/evidence-manifest.json`, JSON.stringify({
  generatedAt: new Date().toISOString(), results,
}, null, 2));

await browser.close();
proc.kill("SIGKILL");
process.exit(e01 && e02 ? 0 : 1);
