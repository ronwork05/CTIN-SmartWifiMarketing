import {
  CSRF_HEADER_NAME,
  readCsrfFromBrowser,
  requiresCsrfHeader,
} from "@/lib/csrf";
import type {
  AdminSessionProfile,
  LoginCredentials,
  SwmErrorEnvelope,
} from "@/lib/types";

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly correlationId?: string;

  constructor(status: number, code: string, message: string, correlationId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
}

function isSameOriginRelativePath(path: string): boolean {
  return path.startsWith("/") && !path.startsWith("//");
}

function isPlainJsonBody(value: unknown): boolean {
  if (value === null || value === undefined) {
    return false;
  }
  if (typeof value === "string") {
    return true;
  }
  if (typeof FormData !== "undefined" && value instanceof FormData) {
    return false;
  }
  if (typeof URLSearchParams !== "undefined" && value instanceof URLSearchParams) {
    return false;
  }
  if (typeof Blob !== "undefined" && value instanceof Blob) {
    return false;
  }
  return typeof value === "object";
}

function extractErrorEnvelope(payload: unknown): SwmErrorEnvelope["error"] | null {
  if (typeof payload !== "object" || payload === null || !("error" in payload)) {
    return null;
  }
  const errObj = (payload as { error?: unknown }).error;
  if (typeof errObj !== "object" || errObj === null) {
    return null;
  }
  const detail = errObj as {
    code?: unknown;
    message?: unknown;
    correlation_id?: unknown;
  };
  if (typeof detail.code !== "string" || typeof detail.message !== "string") {
    return null;
  }
  return {
    code: detail.code,
    message: detail.message,
    correlation_id:
      typeof detail.correlation_id === "string" ? detail.correlation_id : undefined,
  };
}

export const UNAUTHORIZED_EVENT_NAME = "swm:unauthorized";

function notifyUnauthorizedIfSessionExpired(path: string, status: number): void {
  if (status !== 401 || typeof window === "undefined") {
    return;
  }
  const normalized = path.split("?")[0] ?? path;
  if (normalized === "/api/v1/auth/login" || normalized === "/api/v1/auth/me") {
    return;
  }
  window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT_NAME));
}

function fallbackErrorMessage(status: number): { code: string; message: string } {
  if (status === 401) {
    return { code: "UNAUTHENTICATED", message: "Authentication is required to continue." };
  }
  if (status === 403) {
    return { code: "FORBIDDEN", message: "Access denied by server security policy." };
  }
  if (status === 404) {
    return { code: "NOT_FOUND", message: "Requested resource was not found." };
  }
  if (status === 409) {
    return { code: "CONFLICT", message: "Resource state conflict. Refresh and try again." };
  }
  if (status === 429) {
    return { code: "RATE_LIMIT", message: "Too many requests. Please wait and retry." };
  }
  return {
    code: "FAIL_CLOSED",
    message: "Control plane request failed under fail-closed policy.",
  };
}

/**
 * Same-origin API client enforcing INV-2 (relative path only, fail-closed CSRF header sync).
 */
export async function apiRequest<T>(
  path: string,
  init: ApiRequestOptions = {},
): Promise<T> {
  if (!isSameOriginRelativePath(path)) {
    throw new ApiError(
      400,
      "VALIDATION",
      "Only relative same-origin API paths are permitted.",
    );
  }

  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }

  if (requiresCsrfHeader(method, path)) {
    const csrfValue = readCsrfFromBrowser();
    if (!csrfValue) {
      throw new ApiError(
        403,
        "FORBIDDEN",
        "Missing CSRF verification cookie. Please sign in again.",
      );
    }
    headers.set(CSRF_HEADER_NAME, csrfValue);
  }

  let serializedBody: BodyInit | undefined;
  if (init.body !== undefined) {
    if (isPlainJsonBody(init.body)) {
      if (!headers.has("Content-Type")) {
        headers.set("Content-Type", "application/json");
      }
      serializedBody =
        typeof init.body === "string" ? init.body : JSON.stringify(init.body);
    } else {
      serializedBody = init.body as BodyInit;
    }
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      method,
      headers,
      body: serializedBody,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      503,
      "FAIL_CLOSED",
      "Control plane service is currently unreachable.",
    );
  }

  if (!response.ok) {
    notifyUnauthorizedIfSessionExpired(path, response.status);
    const contentType = response.headers.get("content-type") ?? "";
    const headerCorr = response.headers.get("x-request-id") ?? undefined;

    if (contentType.includes("application/json")) {
      try {
        const parsed: unknown = await response.json();
        const envelope = extractErrorEnvelope(parsed);
        if (envelope) {
          throw new ApiError(
            response.status,
            envelope.code,
            envelope.message,
            envelope.correlation_id ?? headerCorr,
          );
        }
      } catch (err) {
        if (err instanceof ApiError) {
          throw err;
        }
      }
    }

    const fallback = fallbackErrorMessage(response.status);
    throw new ApiError(response.status, fallback.code, fallback.message, headerCorr);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    throw new ApiError(
      502,
      "FAIL_CLOSED",
      "Unexpected response format from control plane.",
      response.headers.get("x-request-id") ?? undefined,
    );
  }

  return (await response.json()) as T;
}

export async function fetchCurrentSession(): Promise<AdminSessionProfile> {
  return apiRequest<AdminSessionProfile>("/api/v1/auth/me", { method: "GET" });
}

export async function loginAdmin(
  credentials: LoginCredentials,
): Promise<AdminSessionProfile> {
  const payload: Record<string, string> = {
    email: credentials.email.trim(),
  };
  payload["password"] = credentials.passphrase;

  return apiRequest<AdminSessionProfile>("/api/v1/auth/login", {
    method: "POST",
    body: payload,
  });
}

export async function logoutAdmin(): Promise<void> {
  await apiRequest<void>("/api/v1/auth/logout", {
    method: "POST",
  });
}
