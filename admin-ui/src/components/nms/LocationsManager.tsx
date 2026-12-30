"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  archiveLocation,
  createLocation,
  fetchLocations,
  formatErrorMessage,
  formatUtcTimestamp,
  isConflictError,
  updateLocation,
} from "@/components/nms/nms-api";
import {
  ConflictAlertBanner,
  LocationStatusBadge,
  LocationTypeBadge,
  PermissionDeniedPanel,
} from "@/components/nms/StatusBadges";
import {
  LOCATION_TYPE_RANK,
  LOCATION_TYPES,
  type LocationEntity,
  type LocationStatus,
  type LocationTreeNode,
  type LocationType,
} from "@/components/nms/nms-types";
import { hasPermission } from "@/lib/navigation";

interface ConflictState {
  message: string;
  correlationId?: string;
}

interface LocationFormState {
  parent_id: string;
  location_code: string;
  name: string;
  type: LocationType;
  address: string;
  timezone: string;
  city_code: string;
  region_code: string;
  geo_lat: string;
  geo_lng: string;
  status: LocationStatus;
  snapshot_ref: string;
  row_version: number;
}

function emptyForm(parent: LocationEntity | null): LocationFormState {
  const nextType: LocationType = parent
    ? (LOCATION_TYPES[Math.min(LOCATION_TYPE_RANK[parent.type] + 1, 3)] ?? "ZONE")
    : "SITE";
  return {
    parent_id: parent?.location_id ?? "",
    location_code: "",
    name: "",
    type: nextType,
    address: "",
    timezone: "",
    city_code: "",
    region_code: "",
    geo_lat: "",
    geo_lng: "",
    status: "ACTIVE",
    snapshot_ref: "",
    row_version: 1,
  };
}

function formFromEntity(loc: LocationEntity): LocationFormState {
  return {
    parent_id: loc.parent_id ?? "",
    location_code: loc.location_code,
    name: loc.name,
    type: loc.type,
    address: loc.address ?? "",
    timezone: loc.timezone ?? "",
    city_code: loc.city_code ?? "",
    region_code: loc.region_code ?? "",
    geo_lat: loc.geo_lat === null ? "" : String(loc.geo_lat),
    geo_lng: loc.geo_lng === null ? "" : String(loc.geo_lng),
    status: loc.status,
    snapshot_ref: "",
    row_version: loc.row_version,
  };
}

function collectDescendantIds(
  rootId: string,
  items: readonly LocationEntity[],
): Set<string> {
  const blocked = new Set<string>([rootId]);
  let changed = true;
  while (changed) {
    changed = false;
    for (const item of items) {
      if (
        item.parent_id &&
        blocked.has(item.parent_id) &&
        !blocked.has(item.location_id)
      ) {
        blocked.add(item.location_id);
        changed = true;
      }
    }
  }
  return blocked;
}

function LocationTreeRow({
  node,
  depth,
  collapsedIds,
  canManage,
  onToggleCollapse,
  onAddChild,
  onEdit,
  onArchive,
}: {
  node: LocationTreeNode;
  depth: number;
  collapsedIds: Set<string>;
  canManage: boolean;
  onToggleCollapse: (id: string) => void;
  onAddChild: (parent: LocationEntity) => void;
  onEdit: (loc: LocationEntity) => void;
  onArchive: (loc: LocationEntity) => void;
}) {
  const hasChildren = node.children.length > 0;
  const isCollapsed = collapsedIds.has(node.location_id);
  const canHaveChild =
    LOCATION_TYPE_RANK[node.type] < 3 && node.status !== "ARCHIVED";

  return (
    <>
      <tr className="hover:bg-slate-50/70">
        <td className="px-4 py-3 align-middle">
          <div
            className="flex items-center gap-2"
            style={{ paddingLeft: `${depth * 20}px` }}
          >
            {hasChildren ? (
              <button
                type="button"
                onClick={() => onToggleCollapse(node.location_id)}
                aria-expanded={!isCollapsed}
                aria-label={`${isCollapsed ? "Expand" : "Collapse"} ${node.name}`}
                className="flex h-5 w-5 shrink-0 items-center justify-center rounded border border-slate-300 bg-white font-mono text-[11px] text-slate-600 hover:bg-slate-100"
              >
                {isCollapsed ? "+" : "-"}
              </button>
            ) : (
              <span
                className="inline-block h-5 w-5 shrink-0 text-center text-slate-300"
                aria-hidden="true"
              >
                ·
              </span>
            )}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <LocationTypeBadge type={node.type} />
                <span className="truncate font-semibold text-slate-900">
                  {node.name}
                </span>
              </div>
              <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                {node.location_code}
              </p>
            </div>
          </div>
        </td>
        <td className="px-3 py-3 align-middle">
          <LocationStatusBadge status={node.status} />
        </td>
        <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-600">
          {node.timezone ?? "Inherited"}
        </td>
        <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-600">
          v{node.row_version}
        </td>
        <td className="px-3 py-3 align-middle font-mono text-[11px] text-slate-500">
          {formatUtcTimestamp(node.updated_at)}
        </td>
        <td className="px-4 py-3 text-right align-middle">
          {canManage ? (
            <div className="inline-flex flex-wrap justify-end gap-1.5">
              {canHaveChild ? (
                <button
                  type="button"
                  onClick={() => onAddChild(node)}
                  className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                >
                  + Child
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => onEdit(node)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
              >
                Edit
              </button>
              {node.status !== "ARCHIVED" ? (
                <button
                  type="button"
                  onClick={() => onArchive(node)}
                  className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100"
                >
                  Archive
                </button>
              ) : null}
            </div>
          ) : (
            <span className="text-[11px] text-slate-400">Read-only</span>
          )}
        </td>
      </tr>
      {hasChildren && !isCollapsed
        ? node.children.map((child) => (
            <LocationTreeRow
              key={child.location_id}
              node={child}
              depth={depth + 1}
              collapsedIds={collapsedIds}
              canManage={canManage}
              onToggleCollapse={onToggleCollapse}
              onAddChild={onAddChild}
              onEdit={onEdit}
              onArchive={onArchive}
            />
          ))
        : null}
    </>
  );
}

export function LocationsManager() {
  const { session } = useAuth();
  const canView = hasPermission(session, "nms.view");
  const canManage = hasPermission(session, "nms.manage");
  const canCreateRoot = session?.location_scope.all === true;

  const [items, setItems] = useState<LocationEntity[]>([]);
  const [tree, setTree] = useState<LocationTreeNode[]>([]);
  const [allLocations, setAllLocations] = useState<LocationEntity[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [typeFilter, setTypeFilter] = useState<LocationType | "">("");
  const [statusFilter, setStatusFilter] = useState<LocationStatus | "">("");
  const [includeArchived, setIncludeArchived] = useState(true);
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set());

  // Create / Edit modal state
  const [formOpen, setFormOpen] = useState(false);
  const [editingLocation, setEditingLocation] = useState<LocationEntity | null>(
    null,
  );
  const [form, setForm] = useState<LocationFormState>(() => emptyForm(null));
  const [showGeo, setShowGeo] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [formConflict, setFormConflict] = useState<ConflictState | null>(null);

  // Archive modal state
  const [archiveTarget, setArchiveTarget] = useState<LocationEntity | null>(null);
  const [archiveReason, setArchiveReason] = useState("");
  const [archiveSnapshotRef, setArchiveSnapshotRef] = useState("");
  const [archiving, setArchiving] = useState(false);
  const [archiveError, setArchiveError] = useState<string | null>(null);
  const [archiveConflict, setArchiveConflict] = useState<ConflictState | null>(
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
      const [filtered, full] = await Promise.all([
        fetchLocations({
          type: typeFilter || undefined,
          status: statusFilter || undefined,
          includeArchived,
        }),
        fetchLocations({ includeArchived: true }),
      ]);
      setItems(filtered.items);
      setTree(filtered.tree);
      setAllLocations(full.items);
    } catch (err) {
      setError(formatErrorMessage(err, "Failed to load locations."));
    } finally {
      setLoading(false);
    }
  }, [canView, typeFilter, statusFilter, includeArchived]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const blockedParentIds = useMemo(() => {
    if (!editingLocation) {
      return new Set<string>();
    }
    return collectDescendantIds(editingLocation.location_id, allLocations);
  }, [editingLocation, allLocations]);

  const parentCandidates = useMemo(() => {
    return allLocations.filter(
      (loc) =>
        loc.status !== "ARCHIVED" &&
        LOCATION_TYPE_RANK[loc.type] < 3 &&
        !blockedParentIds.has(loc.location_id),
    );
  }, [allLocations, blockedParentIds]);

  const selectedParent = useMemo(() => {
    if (!form.parent_id) return null;
    return allLocations.find((loc) => loc.location_id === form.parent_id) ?? null;
  }, [allLocations, form.parent_id]);

  const allowedTypes = useMemo(() => {
    if (!selectedParent) {
      return LOCATION_TYPES;
    }
    const minRank = LOCATION_TYPE_RANK[selectedParent.type] + 1;
    return LOCATION_TYPES.filter((t) => LOCATION_TYPE_RANK[t] >= minRank);
  }, [selectedParent]);

  function closeFormModal() {
    setFormOpen(false);
    setEditingLocation(null);
    setFormError(null);
    setFormConflict(null);
  }

  function openCreate(parent: LocationEntity | null) {
    const createCandidates = allLocations.filter(
      (loc) => loc.status !== "ARCHIVED" && LOCATION_TYPE_RANK[loc.type] < 3,
    );
    const initialParent =
      parent ?? (!canCreateRoot ? (createCandidates[0] ?? null) : null);
    setEditingLocation(null);
    setForm(emptyForm(initialParent));
    setShowGeo(false);
    setFormError(null);
    setFormConflict(null);
    setFormOpen(true);
  }

  function openEdit(loc: LocationEntity) {
    setEditingLocation(loc);
    setForm(formFromEntity(loc));
    setShowGeo(
      Boolean(loc.city_code || loc.region_code || loc.geo_lat || loc.geo_lng),
    );
    setFormError(null);
    setFormConflict(null);
    setFormOpen(true);
  }

  function openArchive(loc: LocationEntity) {
    setArchiveTarget(loc);
    setArchiveReason("");
    setArchiveSnapshotRef("");
    setArchiveError(null);
    setArchiveConflict(null);
  }

  function toggleCollapse(id: string) {
    setCollapsedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }

  async function reloadEditingLocation() {
    if (!editingLocation) return;
    setSaving(true);
    try {
      const freshList = await fetchLocations({ includeArchived: true });
      setAllLocations(freshList.items);
      const fresh = freshList.items.find(
        (loc) => loc.location_id === editingLocation.location_id,
      );
      if (fresh) {
        setEditingLocation(fresh);
        setForm(formFromEntity(fresh));
      }
      setFormConflict(null);
      setFormError(null);
      await loadData();
    } catch (err) {
      setFormError(formatErrorMessage(err, "Failed to reload latest version."));
    } finally {
      setSaving(false);
    }
  }

  async function reloadArchiveTarget() {
    if (!archiveTarget) return;
    setArchiving(true);
    try {
      const freshList = await fetchLocations({ includeArchived: true });
      setAllLocations(freshList.items);
      const fresh = freshList.items.find(
        (loc) => loc.location_id === archiveTarget.location_id,
      );
      if (fresh) {
        setArchiveTarget(fresh);
      }
      setArchiveConflict(null);
      setArchiveError(null);
      await loadData();
    } catch (err) {
      setArchiveError(
        formatErrorMessage(err, "Failed to reload latest version."),
      );
    } finally {
      setArchiving(false);
    }
  }

  async function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setFormError(null);
    setFormConflict(null);

    try {
      const common = {
        parent_id: form.parent_id ? form.parent_id : null,
        location_code: form.location_code.trim(),
        name: form.name.trim(),
        type: form.type,
        address: form.address.trim() || null,
        timezone: form.timezone.trim() || null,
        city_code: form.city_code.trim() || null,
        region_code: form.region_code.trim() || null,
        geo_lat: form.geo_lat.trim() || null,
        geo_lng: form.geo_lng.trim() || null,
        snapshot_ref: form.snapshot_ref.trim() || null,
      };

      if (editingLocation) {
        await updateLocation(editingLocation.location_id, {
          row_version: form.row_version,
          ...common,
          status: form.status,
        });
      } else {
        const createStatus =
          form.status === "ARCHIVED" ? "ACTIVE" : form.status;
        await createLocation({
          ...common,
          status: createStatus,
        });
      }

      closeFormModal();
      await loadData();
    } catch (err) {
      if (isConflictError(err)) {
        setFormConflict({
          message: err.message,
          correlationId: err.correlationId,
        });
      } else {
        setFormError(formatErrorMessage(err, "Failed to save location."));
      }
    } finally {
      setSaving(false);
    }
  }

  async function handleArchiveSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!archiveTarget) return;
    setArchiving(true);
    setArchiveError(null);
    setArchiveConflict(null);

    try {
      await archiveLocation(archiveTarget.location_id, {
        row_version: archiveTarget.row_version,
        reason: archiveReason.trim() || null,
        snapshot_ref: archiveSnapshotRef.trim() || null,
      });
      setArchiveTarget(null);
      await loadData();
    } catch (err) {
      if (isConflictError(err)) {
        setArchiveConflict({
          message: err.message,
          correlationId: err.correlationId,
        });
      } else {
        setArchiveError(formatErrorMessage(err, "Failed to archive location."));
      }
    } finally {
      setArchiving(false);
    }
  }

  if (!canView) {
    return (
      <PermissionDeniedPanel
        requiredPermission="nms.view"
        resourceLabel="the Location hierarchy"
      />
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Locations
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Soft CRUD hierarchy (SITE &rarr; BUILDING &rarr; FLOOR &rarr; ZONE)
            with <code className="font-mono text-xs">row_version</code>{" "}
            optimistic locking. Hard delete is prohibited.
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
              onClick={() => openCreate(null)}
              disabled={!canCreateRoot && parentCandidates.length === 0}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              + New Location
            </button>
          ) : null}
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <select
          aria-label="Filter by location type"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value as LocationType | "")}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
        >
          <option value="">All types</option>
          {LOCATION_TYPES.map((locType) => (
            <option key={locType} value={locType}>
              {locType}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by location status"
          value={statusFilter}
          onChange={(e) =>
            setStatusFilter(e.target.value as LocationStatus | "")
          }
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
        >
          <option value="">All statuses</option>
          <option value="ACTIVE">ACTIVE</option>
          <option value="INACTIVE">INACTIVE</option>
          <option value="ARCHIVED">ARCHIVED</option>
        </select>

        <label className="inline-flex items-center gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(e) => setIncludeArchived(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 text-slate-900"
          />
          Show archived
        </label>

        <span className="ml-auto text-xs text-slate-500">
          {items.length} location{items.length === 1 ? "" : "s"}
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

      {/* Tree Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-3">
                  Location Hierarchy
                </th>
                <th scope="col" className="px-3 py-3">
                  Status
                </th>
                <th scope="col" className="px-3 py-3">
                  Timezone
                </th>
                <th scope="col" className="px-3 py-3">
                  Version
                </th>
                <th scope="col" className="px-3 py-3">
                  Updated (UTC)
                </th>
                <th scope="col" className="px-4 py-3 text-right">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {tree.length > 0 ? (
                tree.map((root) => (
                  <LocationTreeRow
                    key={root.location_id}
                    node={root}
                    depth={0}
                    collapsedIds={collapsedIds}
                    canManage={canManage}
                    onToggleCollapse={toggleCollapse}
                    onAddChild={openCreate}
                    onEdit={openEdit}
                    onArchive={openArchive}
                  />
                ))
              ) : (
                <tr>
                  <td
                    colSpan={6}
                    className="px-4 py-10 text-center text-sm text-slate-500"
                  >
                    {loading
                      ? "Loading location hierarchy..."
                      : "No locations match the current scope and filters."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create / Edit Modal */}
      {formOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="location-modal-title"
        >
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => !saving && closeFormModal()}
            aria-hidden="true"
          />
          <div className="relative z-10 w-full max-w-xl rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-start justify-between">
              <div>
                <h2
                  id="location-modal-title"
                  className="text-lg font-semibold text-slate-900"
                >
                  {editingLocation ? "Edit Location" : "Create Location"}
                </h2>
                {editingLocation ? (
                  <p className="mt-0.5 font-mono text-xs text-slate-500">
                    row_version: v{form.row_version}
                  </p>
                ) : null}
              </div>
              <button
                type="button"
                onClick={() => closeFormModal()}
                disabled={saving}
                className="rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100"
              >
                Close
              </button>
            </div>

            <form onSubmit={handleFormSubmit} className="mt-4 space-y-4">
              {formConflict ? (
                <ConflictAlertBanner
                  message={formConflict.message}
                  correlationId={formConflict.correlationId}
                  reloading={saving}
                  onReload={() => void reloadEditingLocation()}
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
                  <span className="font-medium text-slate-700">Parent</span>
                  <select
                    value={form.parent_id}
                    onChange={(e) => {
                      const nextParentId = e.target.value;
                      const parentObj = allLocations.find(
                        (loc) => loc.location_id === nextParentId,
                      );
                      const minRank = parentObj
                        ? LOCATION_TYPE_RANK[parentObj.type] + 1
                        : 0;
                      const validType =
                        LOCATION_TYPE_RANK[form.type] >= minRank
                          ? form.type
                          : (LOCATION_TYPES[Math.min(minRank, 3)] ?? "ZONE");
                      setForm((prev) => ({
                        ...prev,
                        parent_id: nextParentId,
                        type: validType,
                      }));
                    }}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900"
                  >
                    {canCreateRoot ? (
                      <option value="">(Root — no parent)</option>
                    ) : null}
                    {parentCandidates.map((cand) => (
                      <option key={cand.location_id} value={cand.location_id}>
                        [{cand.type}] {cand.name} ({cand.location_code})
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block text-xs">
                  <span className="font-medium text-slate-700">Type</span>
                  <select
                    value={form.type}
                    onChange={(e) =>
                      setForm((prev) => ({
                        ...prev,
                        type: e.target.value as LocationType,
                      }))
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900"
                  >
                    {allowedTypes.map((locType) => (
                      <option key={locType} value={locType}>
                        {locType}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-xs">
                  <span className="font-medium text-slate-700">
                    Location Code *
                  </span>
                  <input
                    required
                    value={form.location_code}
                    onChange={(e) =>
                      setForm((prev) => ({
                        ...prev,
                        location_code: e.target.value,
                      }))
                    }
                    placeholder="bldg-a"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
                  />
                </label>

                <label className="block text-xs">
                  <span className="font-medium text-slate-700">Name *</span>
                  <input
                    required
                    value={form.name}
                    onChange={(e) =>
                      setForm((prev) => ({ ...prev, name: e.target.value }))
                    }
                    placeholder="Building A"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs text-slate-900"
                  />
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-xs">
                  <span className="font-medium text-slate-700">
                    Timezone (IANA, optional)
                  </span>
                  <input
                    value={form.timezone}
                    onChange={(e) =>
                      setForm((prev) => ({ ...prev, timezone: e.target.value }))
                    }
                    placeholder="Asia/Ho_Chi_Minh"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
                  />
                </label>

                <label className="block text-xs">
                  <span className="font-medium text-slate-700">Status</span>
                  <select
                    value={form.status}
                    onChange={(e) =>
                      setForm((prev) => ({
                        ...prev,
                        status: e.target.value as LocationStatus,
                      }))
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900"
                  >
                    <option value="ACTIVE">ACTIVE</option>
                    <option value="INACTIVE">INACTIVE</option>
                    {editingLocation ? (
                      <option value="ARCHIVED">ARCHIVED</option>
                    ) : null}
                  </select>
                </label>
              </div>

              <label className="block text-xs">
                <span className="font-medium text-slate-700">
                  Address (optional)
                </span>
                <input
                  value={form.address}
                  onChange={(e) =>
                    setForm((prev) => ({ ...prev, address: e.target.value }))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs text-slate-900"
                />
              </label>

              <div>
                <button
                  type="button"
                  onClick={() => setShowGeo((prev) => !prev)}
                  className="text-xs font-medium text-slate-600 underline hover:text-slate-900"
                >
                  {showGeo
                    ? "Hide optional Geo metadata"
                    : "Show optional Geo metadata (city / region / coordinates)"}
                </button>
                {showGeo ? (
                  <div className="mt-2 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:grid-cols-2">
                    <label className="block text-xs">
                      <span className="font-medium text-slate-700">
                        city_code
                      </span>
                      <input
                        value={form.city_code}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            city_code: e.target.value,
                          }))
                        }
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                      />
                    </label>
                    <label className="block text-xs">
                      <span className="font-medium text-slate-700">
                        region_code
                      </span>
                      <input
                        value={form.region_code}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            region_code: e.target.value,
                          }))
                        }
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                      />
                    </label>
                    <label className="block text-xs">
                      <span className="font-medium text-slate-700">
                        geo_lat (-90..90)
                      </span>
                      <input
                        value={form.geo_lat}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            geo_lat: e.target.value,
                          }))
                        }
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                      />
                    </label>
                    <label className="block text-xs">
                      <span className="font-medium text-slate-700">
                        geo_lng (-180..180)
                      </span>
                      <input
                        value={form.geo_lng}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            geo_lng: e.target.value,
                          }))
                        }
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                      />
                    </label>
                  </div>
                ) : null}
              </div>

              <label className="block text-xs">
                <span className="font-medium text-slate-700">
                  Snapshot Ref (optional, recorded in audit_logs)
                </span>
                <input
                  value={form.snapshot_ref}
                  onChange={(e) =>
                    setForm((prev) => ({
                      ...prev,
                      snapshot_ref: e.target.value,
                    }))
                  }
                  placeholder="swm-db-cp2-<YYYYMMDD>-<HHMM>Z-01"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
                />
              </label>

              <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
                <button
                  type="button"
                  onClick={() => closeFormModal()}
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
                    : editingLocation
                      ? "Save Changes"
                      : "Create Location"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {/* Soft Archive Modal */}
      {archiveTarget ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="archive-location-title"
        >
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => !archiving && setArchiveTarget(null)}
            aria-hidden="true"
          />
          <div className="relative z-10 w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <h2
              id="archive-location-title"
              className="text-lg font-semibold text-slate-900"
            >
              Archive Location (Soft Delete)
            </h2>
            <p className="mt-1 text-xs text-slate-600">
              Archive{" "}
              <span className="font-semibold text-slate-900">
                {archiveTarget.name}
              </span>{" "}
              (<span className="font-mono">{archiveTarget.location_code}</span>,{" "}
              <span className="font-mono">v{archiveTarget.row_version}</span>).
              Hard delete is forbidden. Active children or non-retired APs will
              return <span className="font-mono">409 CONFLICT</span>.
            </p>

            <form onSubmit={handleArchiveSubmit} className="mt-4 space-y-3">
              {archiveConflict ? (
                <ConflictAlertBanner
                  message={archiveConflict.message}
                  correlationId={archiveConflict.correlationId}
                  reloading={archiving}
                  onReload={() => void reloadArchiveTarget()}
                />
              ) : null}

              {archiveError ? (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
                >
                  {archiveError}
                </div>
              ) : null}

              <label className="block text-xs">
                <span className="font-medium text-slate-700">
                  Reason (optional)
                </span>
                <input
                  value={archiveReason}
                  onChange={(e) => setArchiveReason(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                />
              </label>

              <label className="block text-xs">
                <span className="font-medium text-slate-700">
                  Snapshot Ref (optional)
                </span>
                <input
                  value={archiveSnapshotRef}
                  onChange={(e) => setArchiveSnapshotRef(e.target.value)}
                  placeholder="swm-db-cp2-<YYYYMMDD>-<HHMM>Z-01"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs"
                />
              </label>

              <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
                <button
                  type="button"
                  onClick={() => setArchiveTarget(null)}
                  disabled={archiving}
                  className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={archiving}
                  className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-60"
                >
                  {archiving ? "Archiving..." : "Confirm Archive"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );
}
