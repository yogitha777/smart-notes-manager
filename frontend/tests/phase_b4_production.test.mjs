import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { resolveApiBaseUrl } from "../src/api/envConfig.js";
import {
  apiRequest,
  extractErrorMessage,
  parseJsonSafely,
  setUnauthorizedHandler,
} from "../src/api/client.js";
import { performSessionHydration } from "../src/context/sessionHydration.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.resolve(__dirname, "..");

test("resolveApiBaseUrl enforces HTTPS URLs in production and preserves dev fallback", () => {
  assert.equal(resolveApiBaseUrl(undefined, false), "http://127.0.0.1:8000");
  assert.equal(resolveApiBaseUrl("", false), "http://127.0.0.1:8000");
  assert.equal(
    resolveApiBaseUrl("http://localhost:8000/", false),
    "http://localhost:8000"
  );

  assert.equal(
    resolveApiBaseUrl("https://notes-api.onrender.com/", true),
    "https://notes-api.onrender.com"
  );

  for (const bad of [
    undefined,
    "",
    "   ",
    "http://127.0.0.1:8000",
    "http://notes-api.onrender.com",
    "/api",
    "https://localhost:8000",
    "https://127.0.0.1:8000",
    "https://user:pass@notes-api.onrender.com",
    "https://notes-api.onrender.com?foo=bar",
    "https://notes-api.onrender.com#frag",
  ]) {
    assert.throws(
      () => resolveApiBaseUrl(bad, true),
      /VITE_API_BASE_URL/,
      `Expected production rejection for ${String(bad)}`
    );
  }
});

test("vercel.json configures SPA rewrites, asset exclusion, and baseline security headers", () => {
  const vercelPath = path.join(FRONTEND_DIR, "vercel.json");
  const config = JSON.parse(fs.readFileSync(vercelPath, "utf-8"));

  assert.ok(Array.isArray(config.rewrites) && config.rewrites.length >= 1);
  const spaRewrite = config.rewrites.find((r) => r.destination === "/index.html");
  assert.ok(spaRewrite, "Expected rewrite to /index.html");

  const re = new RegExp(`^${spaRewrite.source}$`);
  assert.ok(re.test("/dashboard"));
  assert.ok(re.test("/subjects/550e8400-e29b-41d4-a716-446655440000"));
  assert.ok(re.test("/shared"));
  assert.ok(re.test("/reset-password"));
  assert.equal(re.test("/assets/index-BzzhGFgL.js"), false);

  const globalHeaders = config.headers?.find((h) => h.source === "/(.*)")?.headers || [];
  const headerMap = Object.fromEntries(globalHeaders.map((h) => [h.key, h.value]));
  assert.equal(headerMap["X-Content-Type-Options"], "nosniff");
  assert.equal(headerMap["Referrer-Policy"], "strict-origin-when-cross-origin");
  assert.equal(headerMap["X-Frame-Options"], "DENY");

  const appSource = fs.readFileSync(path.join(FRONTEND_DIR, "src", "App.jsx"), "utf-8");
  for (const routePath of [
    'path="/dashboard"',
    'path="/subjects/:subjectId"',
    'path="/shared"',
    'path="/reset-password"',
  ]) {
    assert.ok(appSource.includes(routePath), `Missing route ${routePath} in App.jsx`);
  }
});

test("parseJsonSafely and apiRequest guard against empty, malformed, and HTML error payloads", async () => {
  // Empty JSON response body
  const emptyJsonResp = new Response("", {
    status: 502,
    headers: { "content-type": "application/json" },
  });
  assert.equal(await parseJsonSafely(emptyJsonResp), null);

  // Truncated/malformed JSON body
  const malformedJsonResp = new Response('{"detail": "broken', {
    status: 500,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
  assert.equal(await parseJsonSafely(malformedJsonResp), null);

  // Valid JSON body
  const validResp = new Response(JSON.stringify({ detail: "Invalid email or password." }), {
    status: 401,
    headers: { "content-type": "application/json" },
  });
  assert.deepEqual(await parseJsonSafely(validResp), {
    detail: "Invalid email or password.",
  });

  // Fallback error messaging stays clean and status-preserving
  assert.equal(
    extractErrorMessage(null, 502),
    "Server unavailable (502). Please try again later."
  );
  assert.equal(extractErrorMessage(null, 404), "Request failed (404)");

  // apiRequest handles 502 HTML/malformed JSON without throwing SyntaxError or triggering 401 logout
  const originalFetch = globalThis.fetch;
  let unauthorizedCalled = 0;
  setUnauthorizedHandler(() => {
    unauthorizedCalled += 1;
  });

  try {
    globalThis.fetch = async () =>
      new Response("<html><body>Bad Gateway</body></html>", {
        status: 502,
        headers: { "content-type": "text/html" },
      });

    await assert.rejects(
      () => apiRequest("/api/auth/me", { token: "valid-jwt" }),
      (err) =>
        err.status === 502 &&
        err.message === "Server unavailable (502). Please try again later."
    );
    assert.equal(unauthorizedCalled, 0);

    // Malformed JSON claiming application/json still fails gracefully with error.status preserved
    globalThis.fetch = async () =>
      new Response("{truncated", {
        status: 503,
        headers: { "content-type": "application/json" },
      });

    await assert.rejects(
      () => apiRequest("/api/auth/me", { token: "valid-jwt" }),
      (err) => err.status === 503 && err.message.includes("503")
    );
    assert.equal(unauthorizedCalled, 0);

    // Real 401 invokes unauthorizedHandler once
    globalThis.fetch = async () =>
      new Response(JSON.stringify({ detail: "Invalid or expired access token." }), {
        status: 401,
        headers: { "content-type": "application/json" },
      });

    await assert.rejects(
      () => apiRequest("/api/auth/me", { token: "expired-jwt" }),
      (err) => err.status === 401 && err.message === "Invalid or expired access token."
    );
    assert.equal(unauthorizedCalled, 1);
  } finally {
    globalThis.fetch = originalFetch;
    setUnauthorizedHandler(null);
  }
});

test("performSessionHydration clears session on 401 and preserves token on transient errors", async () => {
  // 1. 401 Unauthorized clears local session
  let storedToken = "stale-jwt-token";
  let authUser = { email: "initial" };
  let transientErr = "";
  let finalized = 0;

  const unauthResult = await performSessionHydration({
    getToken: () => storedToken,
    fetchCurrentUser: async () => {
      const err = new Error("Invalid or expired access token.");
      err.status = 401;
      throw err;
    },
    onAuthenticated: (u) => {
      authUser = u;
    },
    onClearSession: () => {
      storedToken = null;
      authUser = null;
      transientErr = "";
    },
    onTransientError: (msg) => {
      transientErr = msg;
    },
    onFinally: () => {
      finalized += 1;
    },
  });

  assert.equal(unauthResult.status, "unauthorized");
  assert.equal(storedToken, null);
  assert.equal(authUser, null);
  assert.equal(finalized, 1);

  // 2. Transient 503 & network errors preserve the JWT and invoke fetch once (no loop)
  for (const simulatedError of [
    Object.assign(new Error("Service unavailable"), { status: 503 }),
    Object.assign(new Error("Internal Server Error"), { status: 500 }),
    new TypeError("Failed to fetch"),
  ]) {
    let token = "valid-jwt-token";
    let fetchCalls = 0;
    let cleared = 0;
    let capturedError = "";

    const res = await performSessionHydration({
      getToken: () => token,
      fetchCurrentUser: async () => {
        fetchCalls += 1;
        throw simulatedError;
      },
      onAuthenticated: () => {
        assert.fail("Should not authenticate on error");
      },
      onClearSession: () => {
        cleared += 1;
        token = null;
      },
      onTransientError: (msg) => {
        capturedError = msg;
      },
    });

    assert.equal(res.status, "transient_error");
    assert.equal(fetchCalls, 1);
    assert.equal(cleared, 0);
    assert.equal(token, "valid-jwt-token");
    assert.ok(capturedError.length > 0);
  }
});
