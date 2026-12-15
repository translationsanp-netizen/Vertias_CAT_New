#!/usr/bin/env node
/**
 * Phase 39 — screenshot the public site.
 *
 * Captures the marketing pages at a desktop width and a mobile width, so layout regressions are
 * visible before anyone reviews the page by hand.
 *
 *   node scripts/capture/shoot-public.mjs [--paths /,/platform,/verify] [--out DIR]
 */

import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const CHROME = "/tmp/chromium";
const PORT = Number(process.env.CDP_PORT || "9251");
const BASE = process.env.APP_BASE || "http://127.0.0.1:4300";
const OUT = process.env.OUT || "/tmp/phase39/shots";

const argOf = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
};
const PATHS = argOf("paths", "/").split(",").filter(Boolean);
mkdirSync(OUT, { recursive: true });

const proc = spawn(CHROME, [
  "--headless=new", "--no-sandbox", "--no-zygote", "--single-process",
  "--disable-dev-shm-usage", "--disable-gpu", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--font-render-hinting=none", "--disable-lcd-text",
  `--remote-debugging-port=${PORT}`, "--user-data-dir=/tmp/pw/public", "about:blank",
], { stdio: ["ignore", "ignore", "ignore"],
     env: { ...process.env, LD_LIBRARY_PATH: "/tmp/al2023/lib:/tmp/tmu-browser/nss/lib" } });

for (let i = 0; i < 120; i++) {
  try { const r = await fetch(`http://127.0.0.1:${PORT}/json/version`); if (r.ok) break; } catch { /* wait */ }
  await sleep(250);
}
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${PORT}`);
const context = browser.contexts()[0];
const page = await context.pages()[0] ?? (await context.newPage());
page.setDefaultTimeout(30000);

const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "tablet", width: 900, height: 1100 },
  { name: "mobile", width: 390, height: 844 },
];

const results = [];
try {
  for (const vp of VIEWPORTS) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    for (const path of PATHS) {
      await page.goto(`${BASE}${path}`, { waitUntil: "networkidle" }).catch(() => {});
      await sleep(900);
      // Trigger every reveal so nothing is captured mid-fade.
      await page.evaluate(() => {
        document.querySelectorAll("[data-reveal], .vc-reveal").forEach((el) => {
          el.classList.add("is-revealed", "vc-is-revealed");
          el.removeAttribute("data-reveal-pending");
        });
        window.scrollTo(0, 0);
      });
      await sleep(500);

      // Lazy images and poster frames have not loaded at scroll-top, so a full-page capture would
      // show empty frames. Scroll the whole document once, wait for decode, then return to the top.
      await page.evaluate(async () => {
        const step = window.innerHeight * 0.8;
        for (let y = 0; y < document.documentElement.scrollHeight; y += step) {
          window.scrollTo(0, y);
          await new Promise((r) => setTimeout(r, 90));
        }
        window.scrollTo(0, 0);
        await Promise.all(
          Array.from(document.images)
            .filter((img) => !img.complete)
            .map((img) => new Promise((r) => { img.onload = img.onerror = r; })),
        );
      });
      await page.waitForLoadState("networkidle").catch(() => {});
      await sleep(700);

      const slug = path === "/" ? "home" : path.replace(/^\//, "").replace(/\//g, "-");
      const file = `${OUT}/${slug}-${vp.name}.png`;
      await page.screenshot({ path: file });
      const h = await page.evaluate(() => document.documentElement.scrollHeight);
      results.push({ path, viewport: vp.name, file, scrollHeight: h });
      console.log(`[shot] ${path} @ ${vp.name} (${vp.width}x${vp.height}) height=${h} -> ${file}`);

      // Full-page capture for the marketing pages at desktop only, where the whole argument matters.
      if (vp.name === "desktop") {
        const full = `${OUT}/${slug}-desktop-full.png`;
        await page.screenshot({ path: full, fullPage: true });
        console.log(`[full] ${path} -> ${full}`);
      }
    }
  }
} finally {
  await browser.close();
  proc.kill("SIGKILL");
}
console.log(`\n${results.length} shots`);
process.exit(0);
