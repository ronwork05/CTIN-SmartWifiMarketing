"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth/AuthProvider";
import { AccessPointFormModal } from "@/components/nms/AccessPointFormModal";
import { ApSessionsTable } from "@/components/nms/ApSessionsTable";
import { CapabilityMatrixPanel } from "@/components/nms/CapabilityMatrixPanel";
import {
  fetchAccessPoint,
  fetchAccessPointSessions,
  fetchLocations,
  fetchVendors,
  formatErrorMessage,
  formatUtcTimestamp,
  isConflictError,
  retireAccessPoint,
} from "@/components/nms/nms-api";
import {
  ApHealthBadge,
  ApStatusBadge,
  ConflictAlertBanner,
  PermissionDeniedPanel,
} from "@/components/nms/StatusBadges";
import type {
  AccessPointView,
  ApSessionsPage,
  LocationEntity,
  SessionLifecycleState,
  SessionObservationState,
  VendorCatalogEntry,
} from "@/components/nms/nms-types";
import { hasPermission } from "@/lib/navigation";

const PAGE_LIMIT = 25;

interface ConflictState {
  message: string;
  correlationId?: string;
}

export function AccessPointDetailView({ apId }: { apId: string }) {
  const { session } = useAuth();
  const canView = hasPermission(session, "nms.view");
  const canManage = hasPermission(session, "nms.manage");

  const [ap, setAp] = useState<AccessPointView | null>(null);
  const [locations, setLocations] = useState<LocationEntity[]>([]);
  const [adapters, setAdapters] = useState<VendorCatalogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [sessionsPage, setSessionsPage] = useState<ApSessionsPage | null>(null);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [lifecycleFilter, setLifecycleFilter] = useState<
    SessionLifecycleState | ""
  >("");
  const [observationFilter, setObservationFilter] = useState<
    SessionObservationState | ""
  >("");
  const [offset, setOffset] = useState(0);

  const [modalKey, setModalKey] = useState(0);
  const [editOpen, setEditOpen] = useState(false);

  const [retireOpen, setRetireOpen] = useState(false);
  const [retireReason, setRetireReason] = useState("");
  const [retireSnapshotRef, setRetireSnapshotRef] = useState("");
  const [retireSnapshotConfirmed, setRetireSnapshotConfirmed] = useState(false);
  const [retiring, setRetiring] = useState(false);
  const [retireError, setRetireError] = useState<string | null>(null);
  const [retireConflict, setRetireConflict] = useState<ConflictState | null>(
    null,
  );

  const loadApDetails = useCallback(async () => {
    if (!canView) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [detail, locResult, catalog] = await Promise.all([
        fetchAccessPoint(apId),
        fetchLocations({ includeArchived: true }),
        fetchVendors(),
      ]);
      setAp(detail);
      setLocations(locResult.items);
      setAdapters(catalog);
    } catch (err) {
      setError(formatErrorMessage(err, "Failed to load access point detail."));
    } finally {
      setLoading(false);
    }
  }, [canView, apId]);

  const loadSessions = useCallback(async () => {
    if (!canView) {
      setSessionsLoading(false);
      return;
    }
    setSessionsLoading(true);
    setSessionsError(null);
    try {
      const page = await fetchAccessPointSessions(apId, {
        lifecycleState: lifecycleFilter || undefined,
        observationState: observationFilter || undefined,
        limit: PAGE_LIMIT,
        offset,
      });
      setSessionsPage(page);
    } catch (err) {
      setSessionsError(
        formatErrorMessage(err, "Failed to load RADIUS sessions."),
      );
    } finally {
      setSessionsLoading(false);
    }
  }, [canView, apId, lifecycleFilter, observationFilter, offset]);

  useEffect(() => {
    void loadApDetails();
  }, [loadApDetails]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const location = useMemo(() => {
    if (!ap) return null;
    return locations.find((item) => item.location_id === ap.location_id) ?? null;
  }, [ap, locations]);

  async function reloadForRetire() {
    setRetiring(true);
    try {
      const fresh = await fetchAccessPoint(apId);
      setAp(fresh);
      setRetireConflict(null);
      setRetireError(null);
    } catch (err) {
      setRetireError(
        formatErrorMessage(err, "Failed to reload latest AP version."),
      );
    } finally {
      setRetiring(false);
    }
  }

  async function handleRetireSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ap) return;
    setRetiring(true);
    setRetireError(null);
    setRetireConflict(null);
    try {
      const updated = await retireAccessPoint(ap.ap_id, {
        row_version: ap.row_version,
        reason: retireReason.trim() || null,
        snapshot_ref: retireSnapshotRef.trim() || null,
      });
      setAp(updated);
      setRetireOpen(false);
    } catch (err) {
      if (isConflictError(err)) {
        setRetireConflict({
          message: err.message,
          correlationId: err.correlationId,
        });
      } else {
        setRetireError(
          formatErrorMessage(err, "Failed to retire access point."),
        );
      }
    } finally {
      setRetiring(false);
    }
  }

  if (!canView) {
    return (
      <PermissionDeniedPanel
        requiredPermission="nms.view"
        resourceLabel="this Access Point"
      />
    );
  }

  if (loading && !ap) {
    return (
      <div className="mx-auto max-w-6xl rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Loading access point details...
      </div>
    );
  }

  if (error && !ap) {
    return (
      <div className="mx-auto max-w-4xl space-y-4">
        <Link
          href="/access-points"
          className="inline-flex text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          &larr; Back to Access Points
        </Link>
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-900"
        >
          {error}
        </div>
      </div>
    );
  }

  if (!ap) {
    return null;
  }

  const ssidEntries = Object.entries(ap.ssid_map);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <Link
            href="/access-points"
            className="text-xs font-medium text-slate-600 hover:text-slate-900"
          >
            &larr; Back to Access Points
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-2.5">
            <h1 className="font-mono text-2xl font-semibold tracking-tight text-slate-900">
              {ap.ap_identifier}
            </h1>
            <ApStatusBadge status={ap.status} />
            <ApHealthBadge
              healthState={ap.health_state}
              telemetryCapabilityState={ap.telemetry_capability_state}
            />
            <span className="rounded-md border border-slate-200 bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-700">
              v{ap.row_version}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Adapter:{" "}
            <span className="font-mono font-medium text-slate-900">
              {ap.vendor_code}
            </span>{" "}
            · Model:{" "}
            <span className="font-mono text-slate-900">
              {ap.model_code ?? "N/A"}
            </span>{" "}
            · Location:{" "}
            <span className="font-medium text-slate-900">
              {location ? `${location.name} (${location.location_code})` : "N/A"}
            </span>
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              void loadApDetails();
              void loadSessions();
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Refresh All
          </button>
          {canManage ? (
            <>
              <button
                type="button"
                onClick={() => {
                  setModalKey((k) => k + 1);
                  setEditOpen(true);
                }}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                Edit AP
              </button>
              {ap.status !== "RETIRED" ? (
                <button
                  type="button"
                  onClick={() => {
                    setRetireReason("");
                    setRetireSnapshotRef("");
                    setRetireSnapshotConfirmed(false);
                    setRetireError(null);
                    setRetireConflict(null);
                    setRetireOpen(true);
                  }}
                  className="rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                >
                  Retire AP
                </button>
              ) : null}
            </>
          ) : null}
        </div>
      </div>

      {/* Metadata Summary Card */}
      <section className="grid gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm md:grid-cols-2 lg:grid-cols-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            AP MAC Hash (Masked)
          </p>
          <p className="mt-1 font-mono text-xs text-slate-900">
            {ap.ap_mac_hash_masked ?? "N/A"}
          </p>
          <p className="mt-0.5 text-[10px] text-slate-500">
            RADIUS shared secret never exposed
          </p>
        </div>

        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Allowed Grant Hosts
          </p>
          <ul className="mt-1 space-y-0.5 font-mono text-xs text-slate-900">
            {ap.allowed_grant_hosts_json.map((host) => (
              <li key={host}>{host}</li>
            ))}
          </ul>
          <p className="mt-0.5 text-[10px] text-slate-500">
            Auth Grant only (https FQDN)
          </p>
        </div>

        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            SSID Map
          </p>
          {ssidEntries.length > 0 ? (
            <ul className="mt-1 space-y-0.5 font-mono text-xs text-slate-900">
              {ssidEntries.map(([ssid, binding]) => (
                <li key={ssid}>
                  {ssid} &rarr; <span className="text-slate-600">{binding}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-xs text-slate-500">N/A</p>
          )}
        </div>

        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Last Updated (UTC)
          </p>
          <p className="mt-1 font-mono text-xs text-slate-900">
            {formatUtcTimestamp(ap.updated_at)}
          </p>
          <p className="mt-0.5 font-mono text-[10px] text-slate-500">
            Created: {formatUtcTimestamp(ap.created_at)}
          </p>
        </div>
      </section>

      {/* Capability Matrix & Manual Runbook Drawer */}
      <CapabilityMatrixPanel
        matrix={ap.capability_matrix}
        apIdentifier={ap.ap_identifier}
      />

      {/* Separated AP Observation Truth & network_sessions table */}
      <ApSessionsTable
        page={sessionsPage}
        loading={sessionsLoading}
        error={sessionsError}
        lifecycleFilter={lifecycleFilter}
        observationFilter={observationFilter}
        onLifecycleFilterChange={(next) => {
          setOffset(0);
          setLifecycleFilter(next);
        }}
        onObservationFilterChange={(next) => {
          setOffset(0);
          setObservationFilter(next);
        }}
        onPageChange={(nextOffset) => setOffset(nextOffset)}
        onRefresh={() => {
          void loadApDetails();
          void loadSessions();
        }}
      />

      {editOpen ? (
        <AccessPointFormModal
          key={modalKey}
          open={editOpen}
          editingAp={ap}
          locations={locations}
          adapters={adapters}
          onClose={() => setEditOpen(false)}
          onReloaded={(fresh) => setAp(fresh)}
          onSaved={(saved) => {
            setAp(saved);
            setEditOpen(false);
            void loadSessions();
          }}
        />
      ) : null}

      {retireOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="retire-detail-title"
        >
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => !retiring && setRetireOpen(false)}
            aria-hidden="true"
          />
          <div className="relative z-10 w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <h2
              id="retire-detail-title"
              className="text-lg font-semibold text-slate-900"
            >
              Retire Access Point (Soft Delete)
            </h2>
            <p className="mt-1 text-xs text-slate-600">
              Retire{" "}
              <span className="font-mono font-semibold text-slate-900">
                {ap.ap_identifier}
              </span>{" "}
              (<span className="font-mono">v{ap.row_version}</span>). Hard
              delete is prohibited.
            </p>

            <form onSubmit={handleRetireSubmit} className="mt-4 space-y-3">
              {retireConflict ? (
                <ConflictAlertBanner
                  message={retireConflict.message}
                  correlationId={retireConflict.correlationId}
                  reloading={retiring}
                  onReload={() => void reloadForRetire()}
                />
              ) : null}

              {retireError ? (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
                >
                  {retireError}
                </div>
              ) : null}

              <label className="block text-xs">
                <span className="font-medium text-slate-700">
                  Reason (optional)
                </span>
                <input
                  value={retireReason}
                  onChange={(e) => setRetireReason(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                />
              </label>

              <label className="block text-xs">
                <span className="font-medium text-slate-700">
                  Snapshot Ref (optional)
                </span>
                <input
                  value={retireSnapshotRef}
                  onChange={(e) => setRetireSnapshotRef(e.target.value)}
                  placeholder="swm-ap22-cp2-<YYYYMMDD>-<HHMM>Z-01"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs"
                />
              </label>

              <label className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11px] text-amber-950">
                <input
                  type="checkbox"
                  checked={retireSnapshotConfirmed}
                  onChange={(e) => setRetireSnapshotConfirmed(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 rounded border-amber-400 text-amber-700"
                  required
                />
                <span>
                  I confirm Snapshot <strong>S1 / S4</strong> has been checked
                  outside the repo before retiring this AP.
                </span>
              </label>

              <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
                <button
                  type="button"
                  onClick={() => setRetireOpen(false)}
                  disabled={retiring}
                  className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={retiring || !retireSnapshotConfirmed}
                  className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-60"
                >
                  {retiring ? "Retiring..." : "Confirm Retire"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );
}
