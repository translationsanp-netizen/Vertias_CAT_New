#!/usr/bin/env node
/**
 * Phase 38 — probe: can Playwright drive the bundled Chromium over CDP?
 *
 * The Chromium shipped by @sparticuz/chromium starts and serves DevTools, but its
 * `--screenshot` command-line mode stalls. Launching it as a long-lived browser and
 * attaching Playwright over CDP avoids that path entirely.
 */

import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const CHROME = process.env.CHROMIUM_PATH || "/tmp/chromium";
const PORT = Number(process.env.CDP_PORT || "9223");
const OUT = process.env.CAPTURE_OUT || "/tmp/phase38/captures";
const URL = process.argv[2] || "data:text/html,<h1>ready</h1>";

mkdirSync(OUT, { recursive: true });

const args = [
  "--headless=new",
  "--no-sandbox",
  "--no-zygote",
  "--single-process",
  "--disable-dev-shm-usage",
  "--disable-gpu",
  "--hide-scrollbars",
  "--force-device-scale-factor=1",
  "--font-render-hinting=none",
  "--disable-lcd-text",
  `--remote-debugging-port=${PORT}`,
  "--user-data-dir=/tmp/pw/profile",
  "about:blank",
];

const proc = spawn(CHROME, args, {
  stdio: ["ignore", "pipe", "pipe"],
  env: { ...process.env, LD_LIBRARY_PATH: "/tmp/al2023/lib:/tmp/tmu-browser/nss/lib" },
});
proc.stderr.on("data", (d) => {
  const line = d.toString();
  if (/DevTools listening/.test(line)) console.log("[chromium]", line.trim());
});

async function waitForDevTools(timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (res.ok) return await res.json();
    } catch {
      /* not up yet */
    }
    await sleep(400);
  }
  throw new Error("DevTools endpoint never became reachable");
}

try {
  const info = await waitForDevTools();
  console.log("[cdp] browser:", info.Browser);

  const browser = await chromium.connectOverCDP(`http://127.0.0.1:${PORT}`);
  const context = browser.contexts()[0] ?? (await browser.newContext());
  const page = context.pages()[0] ?? (await context.newPage());

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(URL, { waitUntil: "load", timeout: 30000 });
  await sleep(500);

  const title = await page.title();
  const text = await page.evaluate(() => document.body?.innerText?.slice(0, 120) ?? "");
  console.log("[page] title:", JSON.stringify(title));
  console.log("[page] text :", JSON.stringify(text));

  const shot = `${OUT}/probe.png`;
  await page.screenshot({ path: shot, type: "png" });
  writeFileSync(`${OUT}/probe.json`, JSON.stringify({ title, text, url: page.url() }, null, 2));
  console.log("[ok] wrote", shot);

  await browser.close();
} catch (err) {
  console.error("[fail]", err.message);
  process.exitCode = 1;
} finally {
  proc.kill("SIGKILL");
}
