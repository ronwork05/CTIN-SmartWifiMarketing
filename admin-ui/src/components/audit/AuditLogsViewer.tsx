"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { fetchAuditLogs } from "@/components/audit/audit-api";
import type {
  AuditLogPage,
  AuditOutcome,
} from "@/components/audit/audit-types";
import {
  formatErrorMessage,
  formatUtcTimestamp,
} from "@/components/nms/nms-api";
import { PermissionDeniedPanel } from "@/components/nms/StatusBadges";
import { hasPermission } from "@/lib/navigation";

const PAGE_LIMIT = 25;

function OutcomeBadge({ outcome }: { outcome: AuditOutcome }) {
  const palette: Record<AuditOutcome, string> = {
    SUCCESS: "border-emerald-200 bg-emerald-50 text-emerald-800",
    DENIED: "border-amber-200 bg-amber-50 text-amber-800",
    FAILED: "border-rose-200 bg-rose-50 text-rose-800",
  };
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${palette[outcome]}`}
    >
      {outcome}
    </span>
  );
}

export function AuditLogsViewer() {
  const { session } = useAuth();
  const canView = hasPermission(session, "audit.view");

  const [page, setPage] = useState<AuditLogPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [actionFilter, setActionFilter] = useState("");
  const [resourceFilter, setResourceFilter] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState<AuditOutcome | "">("");
  const [correlationFilter, setCorrelationFilter] = useState("");
  const [snapshotOnly, setSnapshotOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const loadLogs = useCallback(async () => {
    if (!canView) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAuditLogs({
        action: actionFilter.trim() || undefined,
        resourceType: resourceFilter.trim() || undefined,
        outcome: outcomeFilter || undefined,
        correlationId: correlationFilter.trim() || undefined,
        snapshotOnly,
        limit: PAGE_LIMIT,
        offset,
      });
      setPage(res);
    } catch (err) {
      setError(formatErrorMessage(err, "Failed to load audit logs."));
    } finally {
      setLoading(false);
    }
  }, [
    canView,
    actionFilter,
    resourceFilter,
    outcomeFilter,
    correlationFilter,
    snapshotOnly,
    offset,
  ]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  if (!canView) {
    return (
      <PermissionDeniedPanel
        requiredPermission="audit.view"
        resourceLabel="Audit Logs"
      />
    );
  }

  const canPrev = page !== null && page.offset > 0;
  const canNext = page !== null && page.offset + page.limit < page.total;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Audit Logs (Read-Only · Masked)
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Append-only tenant audit trail in <code className="font-mono text-xs">Etc/UTC</code>{" "}
            including <code className="font-mono text-xs">snapshot_ref</code> references (INV-4).
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadLogs()}
          disabled={loading}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {/* Filters */}
      <div className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-5">
        <input
          value={actionFilter}
          onChange={(e) => {
            setOffset(0);
            setActionFilter(e.target.value);
          }}
          placeholder="Action prefix (e.g. cms.)"
          aria-label="Filter by action prefix"
          className="rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
        />
        <input
          value={resourceFilter}
          onChange={(e) => {
            setOffset(0);
            setResourceFilter(e.target.value);
          }}
          placeholder="resource_type"
          aria-label="Filter by resource type"
          className="rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
        />
        <select
          aria-label="Filter by outcome"
          value={outcomeFilter}
          onChange={(e) => {
            setOffset(0);
            setOutcomeFilter(e.target.value as AuditOutcome | "");
          }}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">All outcomes</option>
          <option value="SUCCESS">SUCCESS</option>
          <option value="DENIED">DENIED</option>
          <option value="FAILED">FAILED</option>
        </select>
        <input
          value={correlationFilter}
          onChange={(e) => {
            setOffset(0);
            setCorrelationFilter(e.target.value);
          }}
          placeholder="correlation_id"
          aria-label="Filter by correlation ID"
          className="rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
        />
        <label className="inline-flex items-center gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={snapshotOnly}
            onChange={(e) => {
              setOffset(0);
              setSnapshotOnly(e.target.checked);
            }}
            className="h-3.5 w-3.5 rounded border-slate-300 text-slate-900"
          />
          With snapshot_ref only
        </label>
      </div>

      {error ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900"
        >
          {error}
        </div>
      ) : null}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <tr>
                <th className="px-4 py-3">Occurred (UTC)</th>
                <th className="px-3 py-3">Action</th>
                <th className="px-3 py-3">Resource</th>
                <th className="px-3 py-3">Outcome</th>
                <th className="px-3 py-3">Snapshot Ref</th>
                <th className="px-3 py-3">Actor / Correlation</th>
                <th className="px-4 py-3 text-right">Detail</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {page && page.items.length > 0 ? (
                page.items.map((entry) => {
                  const isOpen = expandedId === entry.audit_id;
                  return (
                    <tr key={entry.audit_id} className="align-top hover:bg-slate-50/70">
                      <td className="px-4 py-3 font-mono text-[11px] text-slate-600 whitespace-nowrap">
                        {formatUtcTimestamp(entry.occurred_at)}
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] font-semibold text-slate-900">
                        {entry.action}
                      </td>
                      <td className="px-3 py-3 text-[11px]">
                        <p className="font-mono text-slate-800">
                          {entry.resource_type}
                        </p>
                        {entry.resource_id ? (
                          <p className="font-mono text-[10px] text-slate-500">
                            {entry.resource_id}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-3 py-3">
                        <OutcomeBadge outcome={entry.outcome} />
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px]">
                        {entry.snapshot_ref ? (
                          <span className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-amber-900">
                            {entry.snapshot_ref}
                          </span>
                        ) : (
                          <span className="text-slate-400">N/A</span>
                        )}
                      </td>
                      <td className="px-3 py-3 font-mono text-[10px] text-slate-500">
                        <div>actor: {entry.actor_id}</div>
                        <div>corr: {entry.correlation_id ?? "N/A"}</div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedId(isOpen ? null : entry.audit_id)
                          }
                          className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                        >
                          {isOpen ? "Hide" : "View JSON"}
                        </button>
                        {isOpen ? (
                          <pre className="mt-2 max-w-xs overflow-x-auto rounded border border-slate-200 bg-slate-50 p-2 text-left font-mono text-[10px] text-slate-700">
                            {JSON.stringify(entry.detail, null, 2)}
                          </pre>
                        ) : null}
                      </td>
                    </tr>
                  );
                })
              ) : (
                <tr>
                  <td
                    colSpan={7}
                    className="px-4 py-10 text-center text-xs text-slate-500"
                  >
                    {loading
                      ? "Loading audit logs..."
                      : "No audit entries match the current filters."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {page ? (
          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-600">
            <span>
              Total: <strong className="text-slate-900">{page.total}</strong>
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={!canPrev || loading}
                onClick={() => setOffset(Math.max(0, page.offset - page.limit))}
                className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={!canNext || loading}
                onClick={() => setOffset(page.offset + page.limit)}
                className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
