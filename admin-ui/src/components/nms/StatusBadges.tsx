import type {
  ApHealthState,
  ApStatus,
  CapabilityState,
  LocationStatus,
  LocationType,
  SessionLifecycleState,
  SessionObservationState,
} from "@/components/nms/nms-types";

const BASE_BADGE =
  "inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide";

export function LocationTypeBadge({ type }: { type: LocationType }) {
  const palette: Record<LocationType, string> = {
    SITE: "border-slate-300 bg-slate-100 text-slate-800",
    BUILDING: "border-indigo-200 bg-indigo-50 text-indigo-800",
    FLOOR: "border-sky-200 bg-sky-50 text-sky-800",
    ZONE: "border-teal-200 bg-teal-50 text-teal-800",
  };
  return <span className={`${BASE_BADGE} ${palette[type]}`}>{type}</span>;
}

export function LocationStatusBadge({ status }: { status: LocationStatus }) {
  const palette: Record<LocationStatus, string> = {
    ACTIVE: "border-emerald-200 bg-emerald-50 text-emerald-800",
    INACTIVE: "border-amber-200 bg-amber-50 text-amber-800",
    ARCHIVED: "border-slate-300 bg-slate-100 text-slate-600",
  };
  return <span className={`${BASE_BADGE} ${palette[status]}`}>{status}</span>;
}

export function ApStatusBadge({ status }: { status: ApStatus }) {
  const palette: Record<ApStatus, string> = {
    ACTIVE: "border-emerald-200 bg-emerald-50 text-emerald-800",
    INACTIVE: "border-amber-200 bg-amber-50 text-amber-800",
    MAINTENANCE: "border-orange-200 bg-orange-50 text-orange-800",
    RETIRED: "border-slate-300 bg-slate-100 text-slate-600",
  };
  return <span className={`${BASE_BADGE} ${palette[status]}`}>{status}</span>;
}

export function ApHealthBadge({
  healthState,
  telemetryCapabilityState,
}: {
  healthState: ApHealthState;
  telemetryCapabilityState: CapabilityState;
}) {
  const palette: Record<ApHealthState, string> = {
    HEALTHY: "border-emerald-200 bg-emerald-50 text-emerald-800",
    DEGRADED: "border-amber-200 bg-amber-50 text-amber-800",
    OFFLINE: "border-rose-200 bg-rose-50 text-rose-800",
    UNKNOWN: "border-slate-300 bg-slate-100 text-slate-700",
  };
  const tooltip =
    telemetryCapabilityState === "SUPPORTED"
      ? `Telemetry capability: ${telemetryCapabilityState}`
      : `fetch_telemetry = ${telemetryCapabilityState} (INV-3: AP health is never inferred from RADIUS)`;
  return (
    <span className={`${BASE_BADGE} ${palette[healthState]}`} title={tooltip}>
      {healthState}
    </span>
  );
}

export function CapabilityStateBadge({ state }: { state: CapabilityState }) {
  const palette: Record<CapabilityState, string> = {
    SUPPORTED: "border-emerald-200 bg-emerald-50 text-emerald-800",
    UNSUPPORTED: "border-rose-200 bg-rose-50 text-rose-800",
    UNKNOWN: "border-amber-200 bg-amber-50 text-amber-800",
  };
  return <span className={`${BASE_BADGE} ${palette[state]}`}>{state}</span>;
}

export function SessionLifecycleBadge({ state }: { state: SessionLifecycleState }) {
  const palette: Record<SessionLifecycleState, string> = {
    PENDING: "border-amber-200 bg-amber-50 text-amber-800",
    ACTIVE: "border-emerald-200 bg-emerald-50 text-emerald-800",
    ENDED: "border-slate-300 bg-slate-100 text-slate-700",
    FAILED: "border-rose-200 bg-rose-50 text-rose-800",
  };
  return <span className={`${BASE_BADGE} ${palette[state]}`}>{state}</span>;
}

export function SessionObservationBadge({ state }: { state: SessionObservationState }) {
  const palette: Record<SessionObservationState, string> = {
    FRESH: "border-sky-200 bg-sky-50 text-sky-800",
    STALE: "border-orange-200 bg-orange-50 text-orange-800",
    UNKNOWN: "border-slate-300 bg-slate-100 text-slate-700",
  };
  return <span className={`${BASE_BADGE} ${palette[state]}`}>{state}</span>;
}

export function ConflictAlertBanner({
  message,
  correlationId,
  reloading,
  onReload,
}: {
  message: string;
  correlationId?: string;
  reloading?: boolean;
  onReload: () => void;
}) {
  return (
    <div
      role="alert"
      className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950"
    >
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="font-semibold">409 CONFLICT — Version mismatch or blocking state</p>
          <p className="mt-0.5 text-xs text-amber-900">{message}</p>
          {correlationId ? (
            <p className="mt-1 font-mono text-[11px] text-amber-800">
              correlation_id: {correlationId}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          onClick={onReload}
          disabled={reloading}
          className="shrink-0 rounded-md border border-amber-400 bg-white px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {reloading ? "Reloading..." : "Reload latest version"}
        </button>
      </div>
    </div>
  );
}

export function PermissionDeniedPanel({
  requiredPermission,
  resourceLabel,
}: {
  requiredPermission: string;
  resourceLabel: string;
}) {
  return (
    <div
      role="alert"
      className="mx-auto max-w-2xl rounded-xl border border-amber-200 bg-amber-50 p-6 text-amber-950"
    >
      <h1 className="text-lg font-semibold">Access Restricted</h1>
      <p className="mt-2 text-sm text-amber-900">
        Your active session does not hold the required permission{" "}
        <code className="rounded bg-amber-100 px-1.5 py-0.5 font-mono text-xs">
          {requiredPermission}
        </code>{" "}
        to view {resourceLabel}.
      </p>
    </div>
  );
}
