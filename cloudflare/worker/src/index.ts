/**
 * TMU CAT Studio — Cloudflare Edge Gateway Worker
 *
 * Responsibilities:
 * 1. Serves the compiled React/Vite SPA (`frontend/dist`) via Cloudflare Workers
 *    Static Assets with SPA route fallback across all 12 application routes.
 * 2. Routes `/api/*` requests to the dedicated Python FastAPI + lxml + SQLAlchemy
 *    backend container runtime, preserving `Authorization` session tokens,
 *    streaming multipart `.docx` uploads and binary `.docx` exports without
 *    corrupting payloads, and enforcing upload size limits at the edge.
 * 3. Injects standard enterprise security headers and trace request IDs.
 */

export interface Fetcher {
  fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response>;
}

export interface Env {
  ASSETS: Fetcher;
  BACKEND_ORIGIN_URL: string;
  ENVIRONMENT?: string;
  MAX_UPLOAD_BYTES?: string;
  ORIGIN_SHARED_TOKEN?: string;
}

const DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024; // 25 MiB

function withSecurityHeaders(response: Response, requestId: string): Response {
  const headers = new Headers(response.headers);
  headers.set("X-Request-Id", requestId);
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("X-Frame-Options", "SAMEORIGIN");
  headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

function jsonError(
  status: number,
  errorCode: string,
  message: string,
  requestId: string,
): Response {
  const body = JSON.stringify({
    error_code: errorCode,
    stage: "edge_gateway",
    message,
    request_id: requestId,
  });
  return withSecurityHeaders(
    new Response(body, {
      status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    }),
    requestId,
  );
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const requestId = request.headers.get("X-Request-Id") || crypto.randomUUID();
    const url = new URL(request.url);

    // 1. Serve non-API routes from Cloudflare Workers Static Assets (SPA fallback enabled)
    if (!url.pathname.startsWith("/api/")) {
      const assetResponse = await env.ASSETS.fetch(request);
      return withSecurityHeaders(assetResponse, requestId);
    }

    // 2. Validate backend container origin configuration
    const originBase = (env.BACKEND_ORIGIN_URL || "").trim().replace(/\/+$/, "");
    if (!originBase || originBase.includes("<REPLACE_WITH_")) {
      return jsonError(
        503,
        "BACKEND_ORIGIN_UNCONFIGURED",
        "Cloudflare Gateway BACKEND_ORIGIN_URL is not configured for this environment.",
        requestId,
      );
    }

    // 3. Enforce upload payload size ceiling at the edge before forwarding body stream
    const maxBytes = Number(env.MAX_UPLOAD_BYTES || DEFAULT_MAX_UPLOAD_BYTES);
    const contentLengthHeader = request.headers.get("Content-Length");
    if (contentLengthHeader) {
      const declaredBytes = Number(contentLengthHeader);
      if (Number.isFinite(declaredBytes) && declaredBytes > maxBytes) {
        return jsonError(
          413,
          "UPLOAD_TOO_LARGE",
          `Request payload (${declaredBytes} bytes) exceeds maximum limit (${maxBytes} bytes).`,
          requestId,
        );
      }
    }

    // 4. Forward `/api/*` request stream to Python CAT runtime
    const targetUrl = `${originBase}${url.pathname}${url.search}`;
    const upstreamHeaders = new Headers(request.headers);
    upstreamHeaders.delete("host");
    upstreamHeaders.delete("connection");
    upstreamHeaders.delete("keep-alive");
    upstreamHeaders.delete("transfer-encoding");
    upstreamHeaders.set("X-Request-Id", requestId);
    upstreamHeaders.set("X-Forwarded-Host", url.host);
    upstreamHeaders.set("X-Forwarded-Proto", url.protocol.replace(":", ""));
    if (env.ORIGIN_SHARED_TOKEN) {
      upstreamHeaders.set("X-TMU-Origin-Token", env.ORIGIN_SHARED_TOKEN);
    }

    const method = request.method.toUpperCase();
    const hasBody = method !== "GET" && method !== "HEAD";

    try {
      const upstreamResponse = await fetch(targetUrl, {
        method,
        headers: upstreamHeaders,
        body: hasBody ? request.body : undefined,
        redirect: "manual",
      });
      return withSecurityHeaders(upstreamResponse, requestId);
    } catch (err) {
      const detail = err instanceof Error ? err.message : "Upstream connection error";
      return jsonError(
        502,
        "BACKEND_ORIGIN_UNREACHABLE",
        `Unable to reach TMU CAT Python runtime: ${detail}`,
        requestId,
      );
    }
  },
};
