#!/usr/bin/env node
/**
 * Phase 38 — capture the real VeritasCAT application.
 *
 * Drives the built frontend (served by scripts/serve-demo.mjs) against the seeded
 * Meridian Language Partners demonstration database. Every image and video produced
 * here is the actual application rendering actual seeded data.
 *
 * Credentials are read from the environment, used only in a fill() call, cleared
 * before any screenshot, and never written to the manifest or to disk.
 *
 *   DEMO_PASSWORD=... node scripts/capture/capture-all.mjs [--only C03,C08] [--video]
 */

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

// ── configuration ───────────────────────────────────────────────────────────
const CHROME = "/tmp/chromium";
const CDP_PORT = Number(process.env.CDP_PORT || "9225");
const BASE = process.env.APP_BASE || "http://127.0.0.1:4300";
const OUT = process.env.CAPTURE_OUT || "/tmp/phase38/captures";
const PASSWORD = process.env.DEMO_PASSWORD;
const ONLY = (() => {
  const i = process.argv.indexOf("--only");
  return i >= 0 && process.argv[i + 1] ? new Set(process.argv[i + 1].split(",")) : null;
})();
const WANT_VIDEO = process.argv.includes("--video");

if (!PASSWORD) {
  console.error("DEMO_PASSWORD must be set in the environment.");
  process.exit(2);
}

const ORG = { admin: "amara.okonkwo", pm: "jonas.weber", translator: "layla.haddad",
  translator2: "sebastian.vogel", reviewer: "priya.raman", client: "client.contact" };
const DOMAIN = { client: "northbridge-demo.example" };
const emailFor = (role) => `${ORG[role]}@${DOMAIN[role] ?? "meridian-demo.example"}`;

mkdirSync(OUT, { recursive: true });
const manifest = [];
const failures = [];

// ── chromium lifecycle ──────────────────────────────────────────────────────
const profileDir = mkdtempSync(join(tmpdir(), "vc-capture-"));
const proc = spawn(CHROME, [
  "--headless=new", "--no-sandbox", "--no-zygote", "--single-process",
  "--disable-dev-shm-usage", "--disable-gpu", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--font-render-hinting=none", "--disable-lcd-text",
  "--autoplay-policy=no-user-gesture-required",
  `--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${profileDir}`, "about:blank",
], {
  stdio: ["ignore", "ignore", "pipe"],
  env: { ...process.env, LD_LIBRARY_PATH: "/tmp/al2023/lib:/tmp/tmu-browser/nss/lib" },
});
proc.stderr.on("data", () => {});

async function waitForDevTools(timeoutMs = 40000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`);
      if (r.ok) return;
    } catch { /* not up */ }
    await sleep(300);
  }
  throw new Error("Chromium DevTools endpoint never became reachable");
}

let browser, context, page;
let currentRole = null;

/**
 * One Chromium, one page, one role at a time.
 *
 * This Chromium build runs with --single-process (the only mode in which it starts
 * reliably here), and `browser.newContext()` is not supported in that mode — creating
 * one closes the page. So instead of isolated cookie jars, the harness switches roles
 * by signing out and clearing storage between captures. That is closer to how the
 * product is actually used anyway: one person, one session.
 */
async function pageFor(role) {
  if (currentRole === role && page && !page.isClosed()) return page;

  if (!page || page.isClosed()) {
    context = browser.contexts()[0];
    page = context.pages()[0] ?? (await context.newPage());
    page.setDefaultTimeout(25000);
    await page.setViewportSize({ width: 1440, height: 900 });
  }

  // Drop whoever is signed in. Navigating to a public route first guarantees we are
  // outside the authenticated shell before storage is cleared; clearing while on a
  // protected route can leave the SPA mid-redirect.
  try { await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded", timeout: 20000 }); } catch { /* ignore */ }
  try {
    await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  } catch { /* cross-origin or closed */ }
  await context.clearCookies();
  await page.goto(`${BASE}/login`, { waitUntil: "domcontentloaded" });

  await page.locator('input[type="password"]').first().waitFor({ state: "visible", timeout: 25000 });
  await page.locator('input[type="email"], input[name="email"]').first().fill(emailFor(role));
  await page.locator('input[type="password"]').first().fill(PASSWORD);
  await Promise.all([
    page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 }).catch(() => {}),
    page.getByRole("button", { name: /^\s*sign in to workspace\s*$/i }).first().click(),
  ]);
  // Paranoid: nothing containing the password may survive into a screenshot.
  await page.evaluate(() => {
    document.querySelectorAll('input[type="password"]').forEach((el) => (el.value = ""));
  });
  await page.waitForLoadState("networkidle").catch(() => {});
  await sleep(700);
  currentRole = role;
  return page;
}

async function signIn(role) {
  await pageFor(role);
}

async function shot(id, slug, { role = "pm", path, before, full = false, clip } = {}) {
  if (ONLY && !ONLY.has(id)) return;
  const file = `${OUT}/capture-${id}-${slug}.png`;
  try {
    if (role) await signIn(role);
    if (path) await page.goto(`${BASE}${path}`, { waitUntil: "networkidle" });
    if (before) await before();
    await sleep(700);
    await page.screenshot({ path: file, fullPage: full, clip });
    const url = page.url();
    manifest.push({ id, slug, file, role, url: url.replace(BASE, ""), kind: "screenshot" });
    console.log(`[shot] ${id} ${slug}  (${role}) ${url.replace(BASE, "")}`);
  } catch (err) {
    failures.push({ id, slug, error: err.message });
    console.log(`[FAIL] ${id} ${slug}: ${err.message}`);
  }
}

// ── helpers used by capture scripts ─────────────────────────────────────────
const clickText = async (re, opts = {}) => {
  const el = page.getByText(re, { exact: false }).first();
  await el.click(opts);
  await sleep(600);
};

async function openFirstProject(prefer = /Northbridge/) {
  // The portfolio row itself is not a link; each row has an explicit workspace button.
  const row = page.locator("tr, [role='row']").filter({ hasText: prefer }).first();
  const target = (await row.count())
    ? row.getByRole("button", { name: /open workspace|open project/i }).first()
    : page.getByRole("button", { name: /open workspace/i }).first();
  if (await target.count()) {
    await target.click();
    await page.waitForURL((u) => /\/projects\/[^/]+/.test(u.pathname), { timeout: 20000 }).catch(() => {});
    await page.waitForLoadState("networkidle").catch(() => {});
    await sleep(1200);
  }
}

// ── capture plan ────────────────────────────────────────────────────────────
async function run() {
  await waitForDevTools();
  browser = await chromium.connectOverCDP(`http://127.0.0.1:${CDP_PORT}`);
  context = browser.contexts()[0] ?? (await browser.newContext());
  page = context.pages()[0] ?? (await context.newPage());
  page.setDefaultTimeout(25000);
  await page.setViewportSize({ width: 1440, height: 900 });

  // C01 — Operations dashboard (PM)
  await shot("C01", "operations-dashboard", { role: "pm", path: "/dashboard" });

  // C02 — Project portfolio
  await shot("C02", "project-portfolio", { role: "pm", path: "/projects" });

  // C03 — Project detail, three workflow states
  await shot("C03", "project-workflow-states", {
    role: "pm", path: "/projects",
    before: async () => { await openFirstProject(); },
  });

  // C04 — Quick create / project configuration
  await shot("C04", "project-creation", {
    role: "pm", path: "/projects",
    before: async () => {
      const btn = page.getByRole("button", { name: /create project|new project/i }).first();
      if (await btn.count()) { await btn.click(); await sleep(900); }
    },
  });

  // C05 — Translation editor / segment workspace (the CAT editor itself)
  await shot("C05", "translation-workspace", {
    role: "pm", path: "/projects",
    before: async () => {
      await openFirstProject();
      // Third row is the fully translated agreement — the richest editor state.
      const buttons = page.getByRole("button", { name: /open in cat editor/i });
      const n = await buttons.count();
      if (n) { await buttons.nth(n - 1).click(); }
      await page.waitForURL((u) => /editor|documents/.test(u.pathname), { timeout: 20000 }).catch(() => {});
      await page.waitForLoadState("networkidle").catch(() => {});
      await sleep(2000);
    },
  });

  // C06 — My work queue (translator assignment surface)
  await shot("C06", "translator-work-queue", { role: "translator", path: "/my-work" });

  // C07 — Translation memories
  await shot("C07", "translation-memories", { role: "pm", path: "/resources/tm" });

  // C08 — Termbases
  await shot("C08", "terminology", { role: "pm", path: "/resources/termbases" });

  // C09 — Review queue
  await shot("C09", "review-queue", { role: "reviewer", path: "/reviews" });

  // C10 — QA findings
  await shot("C10", "quality-assurance", { role: "pm", path: "/qa" });

  // C11 — Linguistic quality (MQM)
  await shot("C11", "linguistic-quality", { role: "pm", path: "/quality" });

  // C12 — Reports catalogue
  await shot("C12", "reports-catalogue", { role: "pm", path: "/reports" });

  // C13 — Executive report
  await shot("C13", "operational-report", { role: "pm", path: "/reports/summary" });

  // C14 — Workflow templates
  await shot("C14", "workflow-templates", { role: "pm", path: "/workflows/templates" });

  // C15 — SLA escalations
  await shot("C15", "sla-escalations", { role: "pm", path: "/workflows/escalations" });

  // C16 — Deliveries
  await shot("C16", "deliveries", { role: "pm", path: "/deliveries" });

  // C17 — Client handover + attestation
  await shot("C17", "delivery-attestation", { role: "pm", path: "/handover" });

  // C18 — Administration: users and roles
  await shot("C18", "user-administration", { role: "admin", path: "/admin" });

  // C19 — Identity and access
  await shot("C19", "identity-access", { role: "admin", path: "/admin/identity" });

  // C20 — API platform
  await shot("C20", "api-platform", { role: "admin", path: "/admin/api-platform" });

  writeFileSync(`${OUT}/capture-manifest.json`, JSON.stringify({ base: BASE, generatedAt: new Date().toISOString(), captures: manifest, failures }, null, 2));
  console.log(`\n${manifest.length} captured, ${failures.length} failed`);
}

try {
  await run();
} catch (err) {
  console.error("[fatal]", err.message);
  process.exitCode = 1;
} finally {
  try { await browser?.close(); } catch { /* ignore */ }
  proc.kill("SIGKILL");
  try { rmSync(profileDir, { recursive: true, force: true }); } catch { /* ignore */ }
}
