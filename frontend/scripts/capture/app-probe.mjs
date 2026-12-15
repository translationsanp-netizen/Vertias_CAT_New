#!/usr/bin/env node
/**
 * Phase 38 — probe the real application: log in as a demo role and screenshot.
 *
 * Credentials come from the environment and are never written to disk or into the
 * screenshot. The login form is filled and the password field is cleared before any
 * capture, so no credential can appear in a published image.
 */

import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const CHROME = "/tmp/chromium";
const PORT = 9224;
const BASE = process.env.APP_BASE || "http://127.0.0.1:4300";
const OUT = "/tmp/phase38/captures";
const EMAIL = process.env.DEMO_EMAIL;
const PASSWORD = process.env.DEMO_PASSWORD;

if (!EMAIL || !PASSWORD) {
  console.error("DEMO_EMAIL and DEMO_PASSWORD must be set in the environment.");
  process.exit(2);
}

mkdirSync(OUT, { recursive: true });

const proc = spawn(
  CHROME,
  [
    "--headless=new", "--no-sandbox", "--no-zygote", "--single-process",
    "--disable-dev-shm-usage", "--disable-gpu", "--hide-scrollbars",
    "--force-device-scale-factor=1", "--font-render-hinting=none", "--disable-lcd-text",
    `--remote-debugging-port=${PORT}`, "--user-data-dir=/tmp/pw/profile-app", "about:blank",
  ],
  { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, LD_LIBRARY_PATH: "/tmp/al2023/lib:/tmp/tmu-browser/nss/lib" } },
);
proc.stderr.on("data", () => {});

async function waitForDevTools(timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (res.ok) return;
    } catch { /* not yet */ }
    await sleep(300);
  }
  throw new Error("DevTools never came up");
}

try {
  await waitForDevTools();
  const browser = await chromium.connectOverCDP(`http://127.0.0.1:${PORT}`);
  const context = browser.contexts()[0] ?? (await browser.newContext());
  const page = context.pages()[0] ?? (await context.newPage());
  page.setDefaultTimeout(30000);

  await page.setViewportSize({ width: 1440, height: 900 });

  console.log("[nav] login");
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.screenshot({ path: `${OUT}/probe-login.png` });

  // The page offers SSO first and password sign-in second. Target the password
  // form explicitly: the SSO button is correctly disabled until a slug is typed,
  // and a loose "sign in" match grabs it and waits forever.
  const email = page.locator('input[type="email"], input[name="email"], input[name="username"]').first();
  const pass = page.locator('input[type="password"]').first();
  await email.fill(EMAIL);
  await pass.fill(PASSWORD);

  // Clear the password field immediately after submit so it cannot appear in a shot.
  const submit = page.getByRole("button", { name: /^\s*sign in to workspace\s*$/i }).first();
  await Promise.all([
    page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 }).catch(() => {}),
    submit.click(),
  ]);

  // Defensive: blank the field contents if the login form is still mounted.
  await page.evaluate(() => {
    document.querySelectorAll('input[type="password"]').forEach((el) => (el.value = ""));
  });
  await sleep(2500);

  console.log("[nav] landed:", page.url());
  const bodyText = await page.evaluate(() => document.body.innerText.slice(0, 400));
  console.log("[text]", JSON.stringify(bodyText.slice(0, 260)));

  await page.screenshot({ path: `${OUT}/probe-dashboard.png`, fullPage: false });
  console.log("[ok] captures written");

  await browser.close();
} catch (err) {
  console.error("[fail]", err.message);
  process.exitCode = 1;
} finally {
  proc.kill("SIGKILL");
}
