"use client";

import { useMemo, useState, type FormEvent } from "react";
import {
  SnapshotConfirmModal,
  type SnapshotConfirmPayload,
} from "@/components/common/SnapshotConfirmModal";
import {
  createAccessPoint,
  fetchAccessPoint,
  formatErrorMessage,
  isConflictError,
  updateAccessPoint,
} from "@/components/nms/nms-api";
import {
  CapabilityStateBadge,
  ConflictAlertBanner,
} from "@/components/nms/StatusBadges";
import type {
  AccessPointView,
  ApStatus,
  LocationEntity,
  VendorCatalogEntry,
} from "@/components/nms/nms-types";

interface SsidRow {
  id: string;
  ssid: string;
  binding: string;
}

interface ConflictState {
  message: string;
  correlationId?: string;
}

interface AccessPointFormModalProps {
  open: boolean;
  editingAp: AccessPointView | null;
  locations: LocationEntity[];
  adapters: VendorCatalogEntry[];
  onClose: () => void;
  onSaved: (saved: AccessPointView) => void;
  onReloaded?: (fresh: AccessPointView) => void;
}

let rowCounter = 1;
function makeRow(ssid = "", binding = ""): SsidRow {
  rowCounter += 1;
  return { id: `ssid-row-${rowCounter}`, ssid, binding };
}

function buildInitialRows(ap: AccessPointView | null): SsidRow[] {
  if (!ap) {
    return [makeRow("", "")];
  }
  const entries = Object.entries(ap.ssid_map);
  if (entries.length === 0) {
    return [makeRow("", "")];
  }
  return entries.map(([ssid, binding]) => makeRow(ssid, binding));
}

function parseGrantHosts(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((item) => item.trim().toLowerCase())
    .filter((item) => item.length > 0);
}

export function AccessPointFormModal({
  open,
  editingAp,
  locations,
  adapters,
  onClose,
  onSaved,
  onReloaded,
}: AccessPointFormModalProps) {
  const selectableLocations = useMemo(
    () =>
      locations.filter(
        (loc) =>
          loc.status !== "ARCHIVED" ||
          (editingAp !== null && loc.location_id === editingAp.location_id),
      ),
    [locations, editingAp],
  );

  const [locationId, setLocationId] = useState(
    () => editingAp?.location_id ?? selectableLocations[0]?.location_id ?? "",
  );
  const [adapterCode, setAdapterCode] = useState(
    () => editingAp?.vendor_code ?? adapters[0]?.vendor_code ?? "",
  );
  const [modelCode, setModelCode] = useState(() => editingAp?.model_code ?? "");
  const [apIdentifier, setApIdentifier] = useState(
    () => editingAp?.ap_identifier ?? "",
  );
  const [apMac, setApMac] = useState("");
  const [grantHostsText, setGrantHostsText] = useState(() =>
    editingAp ? editingAp.allowed_grant_hosts_json.join("\n") : "",
  );
  const [ssidRows, setSsidRows] = useState<SsidRow[]>(() =>
    buildInitialRows(editingAp),
  );
  const [status, setStatus] = useState<ApStatus>(
    () => editingAp?.status ?? "ACTIVE",
  );
  const [snapshotRef, setSnapshotRef] = useState("");
  const [rowVersion, setRowVersion] = useState(
    () => editingAp?.row_version ?? 1,
  );
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<ConflictState | null>(null);
  const [pendingSensitive, setPendingSensitive] = useState<{
    parsedHosts: string[];
    ssidMap: Record<string, string>;
    summary: string[];
  } | null>(null);

  const selectedAdapter = useMemo(
    () => adapters.find((item) => item.vendor_code === adapterCode) ?? null,
    [adapters, adapterCode],
  );

  if (!open) {
    return null;
  }

  async function handleReloadLatest() {
    if (!editingAp) return;
    setSaving(true);
    try {
      const fresh = await fetchAccessPoint(editingAp.ap_id);
      setLocationId(fresh.location_id);
      setAdapterCode(fresh.vendor_code);
      setModelCode(fresh.model_code ?? "");
      setApIdentifier(fresh.ap_identifier);
      setGrantHostsText(fresh.allowed_grant_hosts_json.join("\n"));
      setSsidRows(buildInitialRows(fresh));
      setStatus(fresh.status);
      setRowVersion(fresh.row_version);
      setApMac("");
      setConflict(null);
      setFormError(null);
      onReloaded?.(fresh);
    } catch (err) {
      setFormError(formatErrorMessage(err, "Failed to reload latest version."));
    } finally {
      setSaving(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setFormError(null);
    setConflict(null);

    const parsedHosts = parseGrantHosts(grantHostsText);
    if (parsedHosts.length === 0) {
      setFormError("Provide at least one bare lowercase HTTPS grant hostname.");
      setSaving(false);
      return;
    }

    const ssidMap: Record<string, string> = {};
    for (const row of ssidRows) {
      const trimmedSsid = row.ssid.trim();
      const trimmedBinding = row.binding.trim();
      if (!trimmedSsid && !trimmedBinding) {
        continue;
      }
      if (!trimmedSsid || !trimmedBinding) {
        setFormError("Each SSID mapping row must specify both SSID and value.");
        setSaving(false);
        return;
      }
      if (Object.prototype.hasOwnProperty.call(ssidMap, trimmedSsid)) {
        setFormError(`Duplicate SSID key "${trimmedSsid}" in SSID Map.`);
        setSaving(false);
        return;
      }
      ssidMap[trimmedSsid] = trimmedBinding;
    }

    const summary: string[] = [];
    if (!editingAp) {
      summary.push(`Register AP: ${apIdentifier.trim()}`);
      summary.push(`allowed_grant_hosts_json: ${parsedHosts.join(", ")}`);
    } else {
      const prevHosts = [...editingAp.allowed_grant_hosts_json].sort().join(",");
      const nextHosts = [...parsedHosts].sort().join(",");
      if (prevHosts !== nextHosts) {
        summary.push(`allowed_grant_hosts_json -> ${parsedHosts.join(", ")}`);
      }
      if (JSON.stringify(editingAp.ssid_map) !== JSON.stringify(ssidMap)) {
        summary.push("ssid_map bindings updated");
      }
      if (editingAp.status !== status) {
        summary.push(`status: ${editingAp.status} -> ${status}`);
      }
    }

    if (summary.length > 0) {
      setSaving(false);
      setPendingSensitive({ parsedHosts, ssidMap, summary });
      return;
    }

    await executeSave(parsedHosts, ssidMap, snapshotRef.trim() || null);
  }

  async function executeSave(
    parsedHosts: string[],
    ssidMap: Record<string, string>,
    effectiveSnapshotRef: string | null,
  ) {
    setSaving(true);
    setFormError(null);
    setConflict(null);
    try {
      let saved: AccessPointView;
      if (editingAp) {
        saved = await updateAccessPoint(editingAp.ap_id, {
          row_version: rowVersion,
          location_id: locationId,
          vendor_code: adapterCode,
          model_code: modelCode.trim() || null,
          ap_identifier: apIdentifier.trim(),
          ...(apMac.trim() ? { ap_mac: apMac.trim() } : {}),
          ssid_map: ssidMap,
          allowed_grant_hosts_json: parsedHosts,
          status,
          snapshot_ref: effectiveSnapshotRef,
        });
      } else {
        const createStatus = status === "RETIRED" ? "ACTIVE" : status;
        saved = await createAccessPoint({
          location_id: locationId,
          vendor_code: adapterCode,
          model_code: modelCode.trim() || null,
          ap_identifier: apIdentifier.trim(),
          ap_mac: apMac.trim() || null,
          ssid_map: ssidMap,
          allowed_grant_hosts_json: parsedHosts,
          status: createStatus,
          snapshot_ref: effectiveSnapshotRef,
        });
      }
      setApMac("");
      setPendingSensitive(null);
      onSaved(saved);
    } catch (err) {
      setPendingSensitive(null);
      if (isConflictError(err)) {
        setConflict({
          message: err.message,
          correlationId: err.correlationId,
        });
      } else {
        setFormError(formatErrorMessage(err, "Failed to save access point."));
      }
    } finally {
      setSaving(false);
    }
  }

  function handleSnapshotConfirm(payload: SnapshotConfirmPayload) {
    if (!pendingSensitive || !payload.snapshotConfirmed) {
      return;
    }
    const effectiveRef = payload.snapshotRef ?? (snapshotRef.trim() || null);
    if (effectiveRef) {
      setSnapshotRef(effectiveRef);
    }
    void executeSave(
      pendingSensitive.parsedHosts,
      pendingSensitive.ssidMap,
      effectiveRef,
    );
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ap-modal-title"
    >
      <div
        className="fixed inset-0 bg-slate-900/50"
        onClick={() => !saving && onClose()}
        aria-hidden="true"
      />
      <div className="relative z-10 max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between">
          <div>
            <h2
              id="ap-modal-title"
              className="text-lg font-semibold text-slate-900"
            >
              {editingAp ? "Edit Access Point" : "Register Access Point"}
            </h2>
            {editingAp ? (
              <p className="mt-0.5 font-mono text-xs text-slate-500">
                row_version: v{rowVersion} · AP Health remains controlled by
                fetch_telemetry capability
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100"
          >
            Close
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {conflict ? (
            <ConflictAlertBanner
              message={conflict.message}
              correlationId={conflict.correlationId}
              reloading={saving}
              onReload={() => void handleReloadLatest()}
            />
          ) : null}

          {formError ? (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
            >
              {formError}
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="font-medium text-slate-700">Location *</span>
              <select
                required
                value={locationId}
                onChange={(e) => setLocationId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900"
              >
                {selectableLocations.map((loc) => (
                  <option key={loc.location_id} value={loc.location_id}>
                    [{loc.type}] {loc.name} ({loc.location_code})
                  </option>
                ))}
              </select>
            </label>

            <label className="block text-xs">
              <span className="font-medium text-slate-700">
                Adapter (from AdapterRegistry) *
              </span>
              <select
                required
                value={adapterCode}
                onChange={(e) => setAdapterCode(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 font-mono text-xs text-slate-900"
              >
                {adapters.map((entry) => (
                  <option key={entry.vendor_code} value={entry.vendor_code}>
                    {entry.vendor_code} (v{entry.adapter_version})
                  </option>
                ))}
              </select>
            </label>
          </div>

          {selectedAdapter ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-slate-900">
                  Adapter Capability Truth
                </span>
                <div className="flex items-center gap-2">
                  <span>fetch_telemetry:</span>
                  <CapabilityStateBadge
                    state={selectedAdapter.tier2.fetch_telemetry ?? "UNKNOWN"}
                  />
                </div>
              </div>
              {selectedAdapter.notes ? (
                <p className="mt-1 text-slate-600">{selectedAdapter.notes}</p>
              ) : null}
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="font-medium text-slate-700">
                AP Identifier *
              </span>
              <input
                required
                value={apIdentifier}
                onChange={(e) => setApIdentifier(e.target.value)}
                placeholder="ctin-lab-ap-02"
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
              />
            </label>

            <label className="block text-xs">
              <span className="font-medium text-slate-700">
                Model Code (optional)
              </span>
              <input
                value={modelCode}
                onChange={(e) => setModelCode(e.target.value)}
                placeholder="AP22-RW"
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
              />
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="font-medium text-slate-700">Status</span>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as ApStatus)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900"
              >
                <option value="ACTIVE">ACTIVE</option>
                <option value="INACTIVE">INACTIVE</option>
                <option value="MAINTENANCE">MAINTENANCE</option>
                {editingAp ? <option value="RETIRED">RETIRED</option> : null}
              </select>
            </label>

            <label className="block text-xs">
              <span className="font-medium text-slate-700">
                AP MAC (optional, hashed in memory)
              </span>
              <input
                value={apMac}
                onChange={(e) => setApMac(e.target.value)}
                placeholder="A8:BA:25:XX:XX:XX"
                autoComplete="off"
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
              />
              <span className="mt-0.5 block text-[10px] text-slate-500">
                Raw MAC is never stored or returned. Leave blank to keep current
                hash.
              </span>
            </label>
          </div>

          <label className="block text-xs">
            <span className="font-medium text-slate-700">
              Allowed Grant Hosts (one bare lowercase HTTPS FQDN per line) *
            </span>
            <textarea
              required
              rows={2}
              value={grantHostsText}
              onChange={(e) => setGrantHostsText(e.target.value)}
              placeholder="captive-2022.aio.cloudauth.net"
              className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
            />
            <span className="mt-0.5 block text-[10px] text-slate-500">
              Auth Grant hosts only (no https:// scheme, no IP, no wildcard).
              Separate from post-connect redirect allowlist.
            </span>
          </label>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-700">
                SSID Map
              </span>
              <button
                type="button"
                onClick={() => setSsidRows((prev) => [...prev, makeRow()])}
                className="rounded-md border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
              >
                + Add SSID
              </button>
            </div>
            <div className="space-y-2">
              {ssidRows.map((row) => (
                <div key={row.id} className="flex items-center gap-2">
                  <input
                    value={row.ssid}
                    onChange={(e) =>
                      setSsidRows((prev) =>
                        prev.map((item) =>
                          item.id === row.id
                            ? { ...item, ssid: e.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="#CTIN-Lab-DemoBasic"
                    className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                    aria-label="SSID name"
                  />
                  <input
                    value={row.binding}
                    onChange={(e) =>
                      setSsidRows((prev) =>
                        prev.map((item) =>
                          item.id === row.id
                            ? { ...item, binding: e.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="basic"
                    className="w-36 rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                    aria-label="SSID profile binding"
                  />
                  <button
                    type="button"
                    onClick={() =>
                      setSsidRows((prev) =>
                        prev.length > 1
                          ? prev.filter((item) => item.id !== row.id)
                          : [makeRow()],
                      )
                    }
                    className="rounded-md border border-slate-200 px-2 py-1.5 text-[11px] text-slate-500 hover:bg-slate-100"
                    aria-label="Remove SSID row"
                  >
                    Remove
                  </button>
                </div>
              ))}
            </div>
          </div>

          <label className="block text-xs">
            <span className="font-medium text-slate-700">
              Snapshot Ref (optional, recorded in audit_logs)
            </span>
            <input
              value={snapshotRef}
              onChange={(e) => setSnapshotRef(e.target.value)}
              placeholder="swm-ap22-cp2-<YYYYMMDD>-<HHMM>Z-01"
              className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs"
            />
          </label>

          <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
            RADIUS shared credentials are managed exclusively out-of-band on the
            server host and are never entered or exposed in this console.
          </p>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={saving}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
            >
              {saving
                ? "Saving..."
                : editingAp
                  ? "Save Changes"
                  : "Register AP"}
            </button>
          </div>
        </form>
      </div>

      <SnapshotConfirmModal
        open={pendingSensitive !== null}
        title="Confirm Sensitive AP Change"
        description="Modifying Auth Grant hosts, SSID mappings, or AP status requires verifying Pre-Change Snapshot S1/S4."
        changeSummary={pendingSensitive?.summary ?? []}
        initialSnapshotRef={snapshotRef}
        confirmLabel={editingAp ? "Confirm & Save AP" : "Confirm & Register AP"}
        submitting={saving}
        onCancel={() => setPendingSensitive(null)}
        onConfirm={handleSnapshotConfirm}
      />
    </div>
  );
}
