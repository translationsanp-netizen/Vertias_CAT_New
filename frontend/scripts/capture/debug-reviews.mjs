#!/usr/bin/env node
/** Phase 38 — why does /reviews render blank for the reviewer role? */
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const P = 9240;
const BASE = "http://127.0.0.1:4300";
const proc = spawn("/tmp/chromium", ["--headless=new","--no-sandbox","--no-zygote","--single-process",
  "--disable-dev-shm-usage","--disable-gpu",`--remote-debugging-port=${P}`,"--user-data-dir=/tmp/pw/dbgrev","about:blank"],
  { stdio:["ignore","ignore","ignore"], env:{...process.env, LD_LIBRARY_PATH:"/tmp/al2023/lib:/tmp/tmu-browser/nss/lib"} });

for (let i=0;i<60;i++){ try{ const r=await fetch(`http://127.0.0.1:${P}/json/version`); if(r.ok) break;}catch{} await sleep(250); }

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${P}`);
const ctx = browser.contexts()[0];
const page = await ctx.newPage();
page.on("console", (m) => console.log("[console]", m.type(), m.text().slice(0, 200)));
page.on("pageerror", (e) => console.log("[pageerror]", e.message.slice(0, 300)));
page.on("response", (r) => {
  if (r.url().includes("/api/")) console.log("[api]", r.status(), r.url().replace(BASE, "").slice(0, 110));
});

await page.goto(`${BASE}/login`, { waitUntil: "domcontentloaded" });
await page.locator('input[type="password"]').first().waitFor();
await page.locator('input[type="email"], input[name="email"]').first().fill("priya.raman@meridian-demo.example");
await page.locator('input[type="password"]').first().fill(process.env.DEMO_PASSWORD);
await Promise.all([
  page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 }).catch(() => {}),
  page.getByRole("button", { name: /^\s*sign in to workspace\s*$/i }).first().click(),
]);
await sleep(1500);
console.log("--- now /reviews ---");
await page.goto(`${BASE}/reviews`, { waitUntil: "networkidle" });
await sleep(3000);
const info = await page.evaluate(() => ({
  url: location.href,
  rootChildren: document.getElementById("root")?.children.length ?? -1,
  bodyLen: document.body.innerText.length,
  text: document.body.innerText.slice(0, 300),
  html: document.body.innerHTML.slice(0, 300),
}));
console.log("[page]", JSON.stringify(info, null, 2));
await page.screenshot({ path: "/tmp/phase38/captures/debug-reviews.png" });
await browser.close();
proc.kill("SIGKILL");
process.exit(0);
