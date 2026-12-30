"use client";

import Link from "next/link";
import { useAuth } from "@/components/auth/AuthProvider";
import { hasPermission, NAV_ITEMS } from "@/lib/navigation";

export default function OverviewPage() {
  const { session } = useAuth();
  const moduleItems = NAV_ITEMS.filter((item) => item.href !== "/");

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Control Plane Overview
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Authenticated session verified via{" "}
            <span className="font-mono">/api/v1/auth/me</span>.
          </p>
        </div>
        <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800">
          INV-1..5 Enforced · CP2-0 Batch 1
        </span>
      </div>

      {session ? (
        <section
          aria-labelledby="session-heading"
          className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
        >
          <h2
            id="session-heading"
            className="text-sm font-semibold uppercase tracking-wide text-slate-500"
          >
            Active Operator Session
          </h2>
          <dl className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-xs text-slate-500">Operator</dt>
              <dd className="mt-0.5 text-sm font-medium text-slate-900">
                {session.display_name}
              </dd>
              <dd className="text-xs text-slate-500">{session.email}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Tenant Scope</dt>
              <dd className="mt-0.5 font-mono text-xs font-medium text-slate-900">
                {session.tenant_id}
              </dd>
              <dd className="mt-0.5 text-xs text-slate-500">
                {session.location_scope.all
                  ? "Location scope: All tenant locations"
                  : `Location scopes: ${session.location_scope.location_ids.length}`}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Roles</dt>
              <dd className="mt-1 flex flex-wrap gap-1.5">
                {session.roles.length > 0 ? (
                  session.roles.map((role) => (
                    <span
                      key={role}
                      className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700"
                    >
                      {role}
                    </span>
                  ))
                ) : (
                  <span className="text-xs text-slate-500">N/A</span>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">MFA Requirement</dt>
              <dd className="mt-0.5 text-sm font-medium text-slate-900">
                {session.mfa_required ? "Required" : "Not required (Lab flag)"}
              </dd>
            </div>
          </dl>

          <div className="mt-5 border-t border-slate-100 pt-4">
            <p className="text-xs font-medium text-slate-500">
              Granted Permissions ({session.permissions.length})
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {session.permissions.length > 0 ? (
                session.permissions.map((perm) => (
                  <span
                    key={perm}
                    className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-xs text-slate-700"
                  >
                    {perm}
                  </span>
                ))
              ) : (
                <span className="text-xs text-slate-500">None assigned</span>
              )}
            </div>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="modules-heading" className="space-y-3">
        <h2
          id="modules-heading"
          className="text-sm font-semibold uppercase tracking-wide text-slate-500"
        >
          CP2-0 NMS Modules
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {moduleItems.map((item) => {
            const permitted = hasPermission(session, item.requiredPermission);
            return (
              <Link
                key={item.href}
                href={item.href}
                className="group rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-slate-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
              >
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-base font-semibold text-slate-900 group-hover:text-slate-700">
                    {item.label}
                  </h3>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      permitted
                        ? "bg-slate-100 text-slate-700"
                        : "bg-amber-50 text-amber-800"
                    }`}
                  >
                    {permitted ? "N/A · Ready" : "Restricted"}
                  </span>
                </div>
                <p className="mt-1.5 text-sm text-slate-600">{item.description}</p>
                {item.requiredPermission ? (
                  <p className="mt-3 font-mono text-xs text-slate-500">
                    Permission: {item.requiredPermission}
                  </p>
                ) : null}
              </Link>
            );
          })}
        </div>
      </section>
    </div>
  );
}
