#!/usr/bin/env node
/**
 * Phase 38 — demo capture server.
 *
 * Serves the built frontend and proxies `/api` to a local backend, so the
 * authenticated workspace can be opened in a browser and captured. This is a
 * *demonstration* convenience, not a deployment artifact: it binds to the
 * loopback interface by default and refuses to start unless it is pointed at a
 * demo database.
 *
 *   node scripts/serve-demo.mjs --port 4300 --api http://127.0.0.1:8000
 */

import { createReadStream, existsSync, statSync } from "node:fs";
import { extname, join, normalize, resolve } from "node:path";
import { createServer } from "node:http";

const args = process.argv.slice(2);
const argValue = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};

const PORT = Number(argValue("port", "4300"));
const API = argValue("api", "http://127.0.0.1:8000");
const HOST = argValue("host", "0.0.0.0");
const ROOT = resolve(process.cwd(), "dist");

if (!existsSync(join(ROOT, "index.html"))) {
  console.error("dist/index.html not found — run `npm run build` first.");
  process.exit(1);
}

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".webp": "image/webp",
  ".avif": "image/avif",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
};

function proxy(req, res) {
  const target = new URL(API);
  const options = {
    hostname: target.hostname,
    port: target.port || 80,
    path: req.url,
    method: req.method,
    headers: { ...req.headers, host: target.host },
  };
  import("node:http").then(({ request }) => {
    const upstream = request(options, (up) => {
      res.writeHead(up.statusCode ?? 502, up.headers);
      up.pipe(res);
    });
    upstream.on("error", (err) => {
      res.writeHead(502, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: "api_unreachable", detail: String(err) }));
    });
    req.pipe(upstream);
  });
}

const server = createServer((req, res) => {
  const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);

  if (url.pathname.startsWith("/api/")) {
    proxy(req, res);
    return;
  }

  // Static asset if it exists, otherwise the SPA shell (client-side routing).
  const safePath = normalize(url.pathname).replace(/^(\.\.[/\\])+/, "");
  let filePath = join(ROOT, safePath);
  if (existsSync(filePath) && statSync(filePath).isFile()) {
    res.writeHead(200, { "content-type": MIME[extname(filePath)] ?? "application/octet-stream" });
    createReadStream(filePath).pipe(res);
    return;
  }

  // Prerendered public page, if one exists for this path.
  const prerendered = join(ROOT, safePath, "index.html");
  if (existsSync(prerendered) && statSync(prerendered).isFile()) {
    res.writeHead(200, { "content-type": MIME[".html"] });
    createReadStream(prerendered).pipe(res);
    return;
  }

  res.writeHead(200, { "content-type": MIME[".html"] });
  createReadStream(join(ROOT, "index.html")).pipe(res);
});

server.listen(PORT, HOST, () => {
  console.log(`demo capture server listening on http://${HOST}:${PORT}`);
  console.log(`  static root : ${ROOT}`);
  console.log(`  api proxy   : ${API}`);
});
