"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth/AuthProvider";
import { AccessPointFormModal } from "@/components/nms/AccessPointFormModal";
import {
  fetchAccessPoint,
  fetchAccessPoints,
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
  ApStatus,
  LocationEntity,
  VendorCatalogEntry,
} from "@/components/nms/nms-types";
import { hasPermission } from "@/lib/navigation";

interface ConflictState {
  message: string;
  correlationId?: string;
}

export function AccessPointsManager() {
  const { session } = useAuth();
  const canView = hasPermission(session, "nms.view");
  const canManage = hasPermission(session, "nms.manage");

  const [accessPoints, setAccessPoints] = useState<AccessPointView[]>([]);
  const [locations, setLocations] = useState<LocationEntity[]>([]);
  const [adapters, setAdapters] = useState<VendorCatalogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [locationFilter, setLocationFilter] = useState("");
  const [includeDescendants, setIncludeDescendants] = useState(true);
  const [statusFilter, setStatusFilter] = useState<ApStatus | "">("");
  const [adapterFilter, setAdapterFilter] = useState("");
  const [includeRetired, setIncludeRetired] = useState(true);

  const [modalKey, setModalKey] = useState(0);
  const [formOpen, setFormOpen] = useState(false);
  const [editingAp, setEditingAp] = useState<AccessPointView | null>(null);

  const [retireTarget, setRetireTarget] = useState<AccessPointView | null>(
    null,
  );
  const [retireReason, setRetireReason] = useState("");
  const [retireSnapshotRef, setRetireSnapshotRef] = useState("");
  const [retireSnapshotConfirmed, setRetireSnapshotConfirmed] = useState(false);
  const [retiring, setRetiring] = useState(false);
  const [retireError, setRetireError] = useState<string | null>(null);
  const [retireConflict, setRetireConflict] = useState<ConflictState | null>(
    null,
  );

  const loadData = useCallback(async () => {
    if (!canView) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [apRows, locResult, catalogRows] = await Promise.all([
        fetchAccessPoints({
          locationId: locationFilter || undefined,
          includeDescendants: locationFilter ? includeDescendants : undefined,
          status: statusFilter || undefined,
          adapterFilter: adapterFilter !== "" ? adapterFilter : undefined,
          includeRetired,
        }),
        fetchLocations({ includeArchived: true }),
        fetchVendors(),
      ]);
      setAccessPoints(apRows);
      setLocations(locResult.items);
      setAdapters(catalogRows);
    } catch (err) {
      setError(formatErrorMessage(err, "Failed to load access points."));
    } finally {
      setLoading(false);
    }
  }, [
    canView,
    locationFilter,
    includeDescendants,
    statusFilter,
    adapterFilter,
    includeRetired,
  ]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const locationMap = useMemo(() => {
    const map = new Map<string, LocationEntity>();
    for (const loc of locations) {
      map.set(loc.location_id, loc);
    }
    return map;
  }, [locations]);

  function openCreate() {
    setEditingAp(null);
    setModalKey((k) => k + 1);
    setFormOpen(true);
  }

  function openEdit(ap: AccessPointView) {
    setEditingAp(ap);
    setModalKey((k) => k + 1);
    setFormOpen(true);
  }

  function openRetire(ap: AccessPointView) {
    setRetireTarget(ap);
    setRetireReason("");
    setRetireSnapshotRef("");
    setRetireSnapshotConfirmed(false);
    setRetireError(null);
    setRetireConflict(null);
  }

  async function reloadRetireTarget() {
    if (!retireTarget) return;
    setRetiring(true);
    try {
      const fresh = await fetchAccessPoint(retireTarget.ap_id);
      setRetireTarget(fresh);
      setRetireConflict(null);
      setRetireError(null);
      await loadData();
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
    if (!retireTarget) return;
    setRetiring(true);
    setRetireError(null);
    setRetireConflict(null);

    try {
      await retireAccessPoint(retireTarget.ap_id, {
        row_version: retireTarget.row_version,
        reason: retireReason.trim() || null,
        snapshot_ref: retireSnapshotRef.trim() || null,
      });
      setRetireTarget(null);
      await loadData();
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
        resourceLabel="Access Points"
      />
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Access Points
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Soft CRUD inventory, truthful Capability Matrix, and RADIUS-derived{" "}
            <code className="font-mono text-xs">last_observed_at</code>. Hard
            delete and raw MAC/secret exposure are prohibited.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            {loading ? "Refreshing..." : "Refresh"}
          </button>
          {canManage ? (
            <button
              type="button"
              onClick={openCreate}
              disabled={locations.length === 0 || adapters.length === 0}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              + Register Access Point
            </button>
          ) : null}
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <select
          aria-label="Filter by location"
          value={locationFilter}
          onChange={(e) => setLocationFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
        >
          <option value="">All authorized locations</option>
          {locations.map((loc) => (
            <option key={loc.location_id} value={loc.location_id}>
              [{loc.type}] {loc.name}
            </option>
          ))}
        </select>

        {locationFilter ? (
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={includeDescendants}
              onChange={(e) => setIncludeDescendants(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-300 text-slate-900"
            />
            Include child locations
          </label>
        ) : null}

        <select
          aria-label="Filter by adapter"
          value={adapterFilter}
          onChange={(e) => setAdapterFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800"
        >
          <option value="">All adapters</option>
          {adapters.map((entry) => (
            <option key={entry.vendor_code} value={entry.vendor_code}>
              {entry.vendor_code}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as ApStatus | "")}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
        >
          <option value="">All statuses</option>
          <option value="ACTIVE">ACTIVE</option>
          <option value="INACTIVE">INACTIVE</option>
          <option value="MAINTENANCE">MAINTENANCE</option>
          <option value="RETIRED">RETIRED</option>
        </select>

        <label className="inline-flex items-center gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={includeRetired}
            onChange={(e) => setIncludeRetired(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 text-slate-900"
          />
          Show retired
        </label>

        <span className="ml-auto text-xs text-slate-500">
          {accessPoints.length} AP{accessPoints.length === 1 ? "" : "s"}
        </span>
      </div>

      {error ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          {error}
        </div>
      ) : null}

      {/* Inventory Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-3">
                  AP Identifier &amp; Model
                </th>
                <th scope="col" className="px-3 py-3">
                  Location
                </th>
                <th scope="col" className="px-3 py-3">
                  Adapter
                </th>
                <th scope="col" className="px-3 py-3">
                  Status
                </th>
                <th scope="col" className="px-3 py-3">
                  AP Health
                </th>
                <th scope="col" className="px-3 py-3">
                  Last Observed (UTC)
                </th>
                <th scope="col" className="px-3 py-3">
                  MAC Hash
                </th>
                <th scope="col" className="px-3 py-3">
                  Ver
                </th>
                <th scope="col" className="px-4 py-3 text-right">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {accessPoints.length > 0 ? (
                accessPoints.map((ap) => {
                  const loc = locationMap.get(ap.location_id);
                  return (
                    <tr key={ap.ap_id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3 align-middle">
                        <Link
                          href={`/access-points/${ap.ap_id}`}
                          className="font-mono font-semibold text-slate-900 underline-offset-2 hover:underline"
                        >
                          {ap.ap_identifier}
                        </Link>
                        <p className="mt-0.5 text-[11px] text-slate-500">
                          {ap.model_code ?? "Model N/A"}
                        </p>
                      </td>
                      <td className="px-3 py-3 align-middle">
                        <p className="font-medium text-slate-800">
                          {loc?.name ?? "Unknown"}
                        </p>
                        {loc ? (
                          <p className="font-mono text-[10px] text-slate-500">
                            {loc.location_code}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-700">
                        <div>{ap.vendor_code}</div>
                        {ap.capability_matrix.manual_runbook_required ? (
                          <span className="text-[10px] text-amber-700">
                            Tier 2 Runbook
                          </span>
                        ) : null}
                      </td>
                      <td className="px-3 py-3 align-middle">
                        <ApStatusBadge status={ap.status} />
                      </td>
                      <td className="px-3 py-3 align-middle">
                        <ApHealthBadge
                          healthState={ap.health_state}
                          telemetryCapabilityState={
                            ap.telemetry_capability_state
                          }
                        />
                      </td>
                      <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-600">
                        {formatUtcTimestamp(ap.last_observed_at)}
                      </td>
                      <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-500">
                        {ap.ap_mac_hash_masked ?? "N/A"}
                      </td>
                      <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-600">
                        v{ap.row_version}
                      </td>
                      <td className="px-4 py-3 text-right align-middle">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          <Link
                            href={`/access-points/${ap.ap_id}`}
                            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Details
                          </Link>
                          {canManage ? (
                            <>
                              <button
                                type="button"
                                onClick={() => openEdit(ap)}
                                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                              >
                                Edit
                              </button>
                              {ap.status !== "RETIRED" ? (
                                <button
                                  type="button"
                                  onClick={() => openRetire(ap)}
                                  className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100"
                                >
                                  Retire
                                </button>
                              ) : null}
                            </>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  );
                })
              ) : (
                <tr>
                  <td
                    colSpan={9}
                    className="px-4 py-10 text-center text-sm text-slate-500"
                  >
                    {loading
                      ? "Loading access points..."
                      : "No access points match the current scope and filters."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {formOpen ? (
        <AccessPointFormModal
          key={modalKey}
          open={formOpen}
          editingAp={editingAp}
          locations={locations}
          adapters={adapters}
          onClose={() => setFormOpen(false)}
          onReloaded={() => void loadData()}
          onSaved={() => {
            setFormOpen(false);
            void loadData();
          }}
        />
      ) : null}

      {/* Soft Retire Modal */}
      {retireTarget ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="retire-ap-title"
        >
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => !retiring && setRetireTarget(null)}
            aria-hidden="true"
          />
          <div className="relative z-10 w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <h2
              id="retire-ap-title"
              className="text-lg font-semibold text-slate-900"
            >
              Retire Access Point (Soft Delete)
            </h2>
            <p className="mt-1 text-xs text-slate-600">
              Retire{" "}
              <span className="font-mono font-semibold text-slate-900">
                {retireTarget.ap_identifier}
              </span>{" "}
              (<span className="font-mono">v{retireTarget.row_version}</span>).
              Hard delete is forbidden; historical sessions and events remain
              intact.
            </p>

            <form onSubmit={handleRetireSubmit} className="mt-4 space-y-3">
              {retireConflict ? (
                <ConflictAlertBanner
                  message={retireConflict.message}
                  correlationId={retireConflict.correlationId}
                  reloading={retiring}
                  onReload={() => void reloadRetireTarget()}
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
                  onClick={() => setRetireTarget(null)}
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
