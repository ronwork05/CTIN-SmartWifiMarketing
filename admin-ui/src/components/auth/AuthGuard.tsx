"use client";

import { useEffect, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthProvider";
import { sanitizeNextPath } from "@/lib/navigation";

export function AuthGuard({ children }: { children: ReactNode }) {
  const { status, session, isSigningOut } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "unauthenticated") {
      if (isSigningOut) {
        router.replace("/login");
        return;
      }
      const target = sanitizeNextPath(pathname);
      const loginUrl =
        target !== "/" ? `/login?next=${encodeURIComponent(target)}` : "/login";
      router.replace(loginUrl);
    }
  }, [status, isSigningOut, pathname, router]);

  if (status === "loading") {
    return (
      <div
        className="flex min-h-screen items-center justify-center bg-slate-50 px-4"
        role="status"
        aria-live="polite"
      >
        <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm">
          <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-slate-200 border-t-slate-800" />
          <p className="text-sm font-medium text-slate-800">
            Verifying administrator session...
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Checking /api/v1/auth/me (fail-closed)
          </p>
        </div>
      </div>
    );
  }

  if (status !== "authenticated" || session === null) {
    return (
      <div
        className="flex min-h-screen items-center justify-center bg-slate-50 px-4"
        role="status"
        aria-live="polite"
      >
        <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm">
          <p className="text-sm font-medium text-slate-800">
            Redirecting to sign in...
          </p>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
