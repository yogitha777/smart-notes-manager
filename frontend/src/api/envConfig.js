const DEV_DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

const DISALLOWED_PROD_HOSTS = new Set([
  "localhost",
  "127.0.0.1",
  "0.0.0.0",
  "::1",
  "[::1]",
]);

export function resolveApiBaseUrl(rawUrl, isProd = false) {
  const trimmed = typeof rawUrl === "string" ? rawUrl.trim() : "";

  if (!isProd) {
    return (trimmed || DEV_DEFAULT_API_BASE_URL).replace(/\/+$/, "");
  }

  if (!trimmed) {
    throw new Error(
      "Production build/runtime error: VITE_API_BASE_URL is required and must be an absolute https:// URL."
    );
  }

  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error(
      "Production build/runtime error: VITE_API_BASE_URL is not a valid URL."
    );
  }

  if (parsed.protocol !== "https:" || !parsed.hostname) {
    throw new Error(
      "Production build/runtime error: VITE_API_BASE_URL must be an absolute https:// URL."
    );
  }

  if (parsed.username || parsed.password) {
    throw new Error(
      "Production build/runtime error: VITE_API_BASE_URL must not contain embedded credentials."
    );
  }

  if (parsed.search || parsed.hash) {
    throw new Error(
      "Production build/runtime error: VITE_API_BASE_URL must not contain query strings or fragments."
    );
  }

  const host = parsed.hostname.toLowerCase();
  if (DISALLOWED_PROD_HOSTS.has(host) || host.endsWith(".localhost")) {
    throw new Error(
      "Production build/runtime error: VITE_API_BASE_URL must not target localhost or loopback in production."
    );
  }

  return trimmed.replace(/\/+$/, "");
}
