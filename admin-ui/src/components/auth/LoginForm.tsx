"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError, loginAdmin } from "@/lib/api-client";
import { useAuth } from "@/components/auth/AuthProvider";
import { sanitizeNextPath } from "@/lib/navigation";

export function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { status, setAuthenticatedSession } = useAuth();

  const [email, setEmail] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [correlationId, setCorrelationId] = useState<string | null>(null);

  const safeNext = sanitizeNextPath(searchParams.get("next"));

  useEffect(() => {
    if (status === "authenticated") {
      router.replace(safeNext);
    }
  }, [status, safeNext, router]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setCorrelationId(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !passphrase) {
      setErrorMessage("Please enter both administrator email and password.");
      return;
    }

    setSubmitting(true);
    try {
      const profile = await loginAdmin({
        email: trimmedEmail,
        passphrase,
      });
      setPassphrase("");
      setAuthenticatedSession(profile);
      router.replace(safeNext);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
        setCorrelationId(err.correlationId ?? null);
      } else {
        setErrorMessage("Sign-in failed under fail-closed policy. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
      <div className="mb-6">
        <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
          <span className="h-2 w-2 rounded-full bg-emerald-500" aria-hidden="true" />
          Control Plane · CP2-0 NMS
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">
          CTIN Smart WiFi Marketing
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Sign in to the isolated administrator console.
        </p>
      </div>

      {errorMessage ? (
        <div
          role="alert"
          className="mb-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
        >
          <p className="font-medium">{errorMessage}</p>
          {correlationId ? (
            <p className="mt-1 font-mono text-xs text-red-700">
              Correlation ID: {correlationId}
            </p>
          ) : null}
        </div>
      ) : null}

      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div>
          <label
            htmlFor="admin-email"
            className="mb-1.5 block text-sm font-medium text-slate-700"
          >
            Email
          </label>
          <input
            id="admin-email"
            name="email"
            type="email"
            autoComplete="username"
            required
            disabled={submitting}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Enter administrator email"
            className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 shadow-sm transition placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/10 disabled:cursor-not-allowed disabled:bg-slate-100"
          />
        </div>

        <div>
          <label
            htmlFor="admin-passphrase"
            className="mb-1.5 block text-sm font-medium text-slate-700"
          >
            Password
          </label>
          <input
            id="admin-passphrase"
            name="passphrase"
            type="password"
            autoComplete="current-password"
            required
            disabled={submitting}
            value={passphrase}
            onChange={(e) => setPassphrase(e.target.value)}
            placeholder="Enter your password"
            className="block w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 shadow-sm transition placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/10 disabled:cursor-not-allowed disabled:bg-slate-100"
          />
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="mt-2 inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {submitting ? (
            <>
              <span
                className="mr-2 h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white"
                aria-hidden="true"
              />
              Signing in...
            </>
          ) : (
            "Sign in"
          )}
        </button>
      </form>

      <div className="mt-6 border-t border-slate-100 pt-4 text-xs text-slate-500">
        <p>
          Host-only <span className="font-mono">SameSite=Strict</span> session &amp;
          double-submit CSRF protection enforced server-side.
        </p>
        <p className="mt-1">
          All authentication events are recorded in <span className="font-mono">Etc/UTC</span>.
        </p>
      </div>
    </div>
  );
}
