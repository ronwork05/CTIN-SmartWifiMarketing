"use client";

import Link from "next/link";
import { useAuth } from "@/components/auth/AuthProvider";
import { hasPermission } from "@/lib/navigation";

interface PendingModuleNoticeProps {
  title: string;
  description: string;
  ownerTask: string;
  requiredPermission: string;
}

export function PendingModuleNotice({
  title,
  description,
  ownerTask,
  requiredPermission,
}: PendingModuleNoticeProps) {
  const { session } = useAuth();
  const permitted = hasPermission(session, requiredPermission);

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {title}
          </h1>
          <p className="mt-1 text-sm text-slate-600">{description}</p>
        </div>
        <span className="inline-flex items-center rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-700">
          Scheduled: {ownerTask}
        </span>
      </div>

      {!permitted ? (
        <div
          role="alert"
          className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
        >
          <p className="font-medium">Permission notice</p>
          <p className="mt-1">
            Your current session does not list{" "}
            <span className="font-mono">{requiredPermission}</span>. Access is
            always enforced server-side by the backend API.
          </p>
        </div>
      ) : null}

      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
              Data Status
            </p>
            <p className="mt-1 text-lg font-semibold text-slate-900">N/A</p>
            <p className="mt-0.5 text-xs text-slate-500">
              Backend API scheduled in {ownerTask}
            </p>
          </div>
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
              Required Permission
            </p>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-900">
              {requiredPermission}
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              Session check: {permitted ? "Listed" : "Missing"}
            </p>
          </div>
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
              Scope Guardrail
            </p>
            <p className="mt-1 text-sm font-semibold text-slate-900">
              CP2-0 Scaffold Only
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              No fabricated counts · Zero CP3 UI
            </p>
          </div>
        </div>

        <div className="mt-6 flex items-center justify-between border-t border-slate-100 pt-4">
          <p className="text-xs text-slate-500">
            This route shell is protected by <span className="font-mono">AuthGuard</span>{" "}
            (<span className="font-mono">/api/v1/auth/me</span>).
          </p>
          <Link
            href="/"
            className="text-sm font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
          >
            Back to Overview
          </Link>
        </div>
      </div>
    </div>
  );
}
