"use client";

import {
  formatAgeSeconds,
  formatBytes,
  formatUtcTimestamp,
} from "@/components/nms/nms-api";
import {
  ApHealthBadge,
  CapabilityStateBadge,
  SessionLifecycleBadge,
  SessionObservationBadge,
} from "@/components/nms/StatusBadges";
import type {
  ApSessionsPage,
  SessionLifecycleState,
  SessionObservationState,
} from "@/components/nms/nms-types";

interface ApSessionsTableProps {
  page: ApSessionsPage | null;
  loading: boolean;
  error: string | null;
  lifecycleFilter: SessionLifecycleState | "";
  observationFilter: SessionObservationState | "";
  onLifecycleFilterChange: (next: SessionLifecycleState | "") => void;
  onObservationFilterChange: (next: SessionObservationState | "") => void;
  onPageChange: (nextOffset: number) => void;
  onRefresh: () => void;
}

export function ApSessionsTable({
  page,
  loading,
  error,
  lifecycleFilter,
  observationFilter,
  onLifecycleFilterChange,
  onObservationFilterChange,
  onPageChange,
  onRefresh,
}: ApSessionsTableProps) {
  const canPrev = page !== null && page.offset > 0;
  const canNext = page !== null && page.offset + page.limit < page.total;

  return (
    <div className="space-y-4">
      {/* Block 1: Device-level observation truth (strictly separated from network_sessions) */}
      <section
        aria-labelledby="ap-observation-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2
              id="ap-observation-heading"
              className="text-base font-semibold text-slate-900"
            >
              AP Observation Truth (Device Level)
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Kept strictly separate from client session states. RADIUS accounting updates{" "}
              <code className="font-mono">last_observed_at</code> but never replaces{" "}
              <code className="font-mono">fetch_telemetry</code>.
            </p>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? "Refreshing..." : "Refresh"}
          </button>
        </div>

        {page ? (
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                ap.health_state
              </p>
              <div className="mt-2">
                <ApHealthBadge
                  healthState={page.ap_observation.health_state}
                  telemetryCapabilityState={
                    page.ap_observation.telemetry_capability_state
                  }
                />
              </div>
              <p className="mt-2 text-[11px] text-slate-600">
                fetch_telemetry:{" "}
                <CapabilityStateBadge
                  state={page.ap_observation.telemetry_capability_state}
                />
              </p>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                ap.last_observed_at (RADIUS)
              </p>
              <p className="mt-2 font-mono text-sm font-semibold text-slate-900">
                {formatUtcTimestamp(page.ap_observation.last_observed_at)}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                Derived from latest RADIUS Accounting event
              </p>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                Observation Threshold
              </p>
              <p className="mt-2 font-mono text-sm font-semibold text-slate-900">
                STALE &gt; {page.stale_threshold_seconds}s
              </p>
              <p className="mt-1 font-mono text-[11px] text-slate-500">
                data_as_of: {formatUtcTimestamp(page.data_as_of)}
              </p>
            </div>
          </div>
        ) : (
          <p className="mt-3 text-xs text-slate-500">
            {loading ? "Loading device observation..." : "Observation summary unavailable."}
          </p>
        )}
      </section>

      {/* Block 2: Recent network_sessions separating lifecycle_state vs observation_state */}
      <section
        aria-labelledby="ap-sessions-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="flex flex-col gap-3 border-b border-slate-200 pb-4 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <h2
              id="ap-sessions-heading"
              className="text-base font-semibold text-slate-900"
            >
              Recent RADIUS Sessions (network_sessions)
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              <code className="font-mono">lifecycle_state</code> (Data Plane confirmed) is
              strictly separated from{" "}
              <code className="font-mono">observation_state</code> (FRESH / STALE / UNKNOWN).
              STALE never infers ENDED.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-slate-600">
              <span className="sr-only">Filter by lifecycle state</span>
              <select
                value={lifecycleFilter}
                onChange={(e) =>
                  onLifecycleFilterChange(
                    e.target.value as SessionLifecycleState | "",
                  )
                }
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-slate-500 focus:outline-none"
              >
                <option value="">All lifecycle states</option>
                <option value="PENDING">PENDING</option>
                <option value="ACTIVE">ACTIVE</option>
                <option value="ENDED">ENDED</option>
                <option value="FAILED">FAILED</option>
              </select>
            </label>

            <label className="text-xs text-slate-600">
              <span className="sr-only">Filter by observation state</span>
              <select
                value={observationFilter}
                onChange={(e) =>
                  onObservationFilterChange(
                    e.target.value as SessionObservationState | "",
                  )
                }
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-slate-500 focus:outline-none"
              >
                <option value="">All observation states</option>
                <option value="FRESH">FRESH</option>
                <option value="STALE">STALE</option>
                <option value="UNKNOWN">UNKNOWN</option>
              </select>
            </label>
          </div>
        </div>

        {error ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
          >
            {error}
          </div>
        ) : null}

        <div className="mt-4 overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <tr>
                <th scope="col" className="px-3 py-2.5">
                  Session / Acct-Session-Id
                </th>
                <th scope="col" className="px-3 py-2.5">
                  Lifecycle State
                </th>
                <th scope="col" className="px-3 py-2.5">
                  Observation State
                </th>
                <th scope="col" className="px-3 py-2.5">
                  Started (UTC)
                </th>
                <th scope="col" className="px-3 py-2.5">
                  Last Observed &amp; Age
                </th>
                <th scope="col" className="px-3 py-2.5">
                  Ended / Reason
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  Bytes (In / Out)
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {page && page.items.length > 0 ? (
                page.items.map((sess) => (
                  <tr key={sess.session_id} className="hover:bg-slate-50/70">
                    <td className="px-3 py-2.5 align-top">
                      <p className="font-mono text-[11px] font-semibold text-slate-900">
                        {sess.external_session_id ?? "N/A"}
                      </p>
                      <p
                        className="mt-0.5 font-mono text-[10px] text-slate-500"
                        title={`session_id: ${sess.session_id}`}
                      >
                        {sess.session_id.slice(0, 8)}...
                      </p>
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <SessionLifecycleBadge state={sess.lifecycle_state} />
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <SessionObservationBadge state={sess.observation_state} />
                      {sess.observation_state !== sess.stored_observation_state ? (
                        <p className="mt-1 text-[10px] text-slate-500">
                          stored: {sess.stored_observation_state}
                        </p>
                      ) : null}
                    </td>
                    <td className="px-3 py-2.5 align-top font-mono text-[11px] text-slate-700">
                      {formatUtcTimestamp(sess.started_at)}
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <p className="font-mono text-[11px] text-slate-700">
                        {formatUtcTimestamp(sess.last_observed_at)}
                      </p>
                      <p className="mt-0.5 font-mono text-[10px] text-slate-500">
                        age: {formatAgeSeconds(sess.observation_age_seconds)}
                      </p>
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <p className="font-mono text-[11px] text-slate-700">
                        {formatUtcTimestamp(sess.ended_at)}
                      </p>
                      {sess.end_reason ? (
                        <p className="mt-0.5 text-[10px] text-slate-500">
                          {sess.end_reason}
                        </p>
                      ) : null}
                    </td>
                    <td className="px-3 py-2.5 text-right align-top font-mono text-[11px] text-slate-700">
                      <div>{formatBytes(sess.bytes_in)}</div>
                      <div className="text-slate-500">
                        {formatBytes(sess.bytes_out)}
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td
                    colSpan={7}
                    className="px-3 py-8 text-center text-xs text-slate-500"
                  >
                    {loading
                      ? "Loading RADIUS sessions..."
                      : "No sessions recorded for the selected filters."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {page ? (
          <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-600">
            <span>
              Total: <span className="font-semibold text-slate-900">{page.total}</span>
              {page.total > 0
                ? ` (showing ${page.offset + 1}–${Math.min(
                    page.offset + page.limit,
                    page.total,
                  )})`
                : ""}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={!canPrev || loading}
                onClick={() => onPageChange(Math.max(0, page.offset - page.limit))}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={!canNext || loading}
                onClick={() => onPageChange(page.offset + page.limit)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        ) : null}
      </section>
    </div>
  );
}
