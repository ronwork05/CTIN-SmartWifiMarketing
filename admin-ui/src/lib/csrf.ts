export const CSRF_JAR_KEY = "swm_admin_csrf";
export const CSRF_HEADER_NAME = "X-CSRF-Token";

const STATE_CHANGING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const CSRF_EXEMPT_PATHS = new Set(["/api/v1/auth/login"]);

/**
 * Normalize a relative API path by stripping query string and hash fragment.
 */
function normalizeApiPath(rawPath: string): string {
  const withoutHash = rawPath.split("#")[0] ?? rawPath;
  const withoutQuery = withoutHash.split("?")[0] ?? withoutHash;
  if (withoutQuery.length > 1 && withoutQuery.endsWith("/")) {
    return withoutQuery.slice(0, -1);
  }
  return withoutQuery;
}

/**
 * Read the double-submit CSRF value from browser storage (`swm_admin_csrf`).
 * Returns null during SSR or when absent/empty.
 */
export function readCsrfFromBrowser(): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  const rawJar = document.cookie;
  if (!rawJar) {
    return null;
  }

  const entries = rawJar.split(";");
  for (const entry of entries) {
    const eqIndex = entry.indexOf("=");
    if (eqIndex <= 0) {
      continue;
    }
    const name = entry.slice(0, eqIndex).trim();
    if (name !== CSRF_JAR_KEY) {
      continue;
    }
    const encoded = entry.slice(eqIndex + 1).trim();
    if (!encoded) {
      return null;
    }
    try {
      const decoded = decodeURIComponent(encoded).trim();
      return decoded.length > 0 ? decoded : null;
    } catch {
      return null;
    }
  }

  return null;
}

/**
 * Enforce CSRF double-submit header on all state-changing `/api/v1/*` requests
 * except `POST /api/v1/auth/login` (locked Batch 1 contract).
 */
export function requiresCsrfHeader(method: string, path: string): boolean {
  const upperMethod = method.toUpperCase();
  if (!STATE_CHANGING_METHODS.has(upperMethod)) {
    return false;
  }
  const normalizedPath = normalizeApiPath(path);
  if (!normalizedPath.startsWith("/api/v1/")) {
    return false;
  }
  return !CSRF_EXEMPT_PATHS.has(normalizedPath);
}
