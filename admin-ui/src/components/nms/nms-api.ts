import { ApiError, apiRequest } from "@/lib/api-client";
import type {
  AccessPointCreatePayload,
  AccessPointRetirePayload,
  AccessPointUpdatePayload,
  AccessPointView,
  ApSessionsPage,
  ApStatus,
  LocationArchivePayload,
  LocationCreatePayload,
  LocationEntity,
  LocationListResult,
  LocationStatus,
  LocationType,
  LocationUpdatePayload,
  SessionLifecycleState,
  SessionObservationState,
  VendorCatalogEntry,
} from "@/components/nms/nms-types";

function buildQuery(entries: Record<string, string | number | boolean | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(entries)) {
    if (value !== undefined && value !== "") {
      params.set(key, String(value));
    }
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

export function isConflictError(err: unknown): err is ApiError {
  return err instanceof ApiError && (err.status === 409 || err.code === "CONFLICT");
}

export function formatErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    return err.message;
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}

export function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) {
    return "N/A";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "N/A";
  }
  const year = date.getUTCFullYear();
  const month = String(date.getUTCMonth() + 1).padStart(2, "0");
  const day = String(date.getUTCDate()).padStart(2, "0");
  const hours = String(date.getUTCHours()).padStart(2, "0");
  const minutes = String(date.getUTCMinutes()).padStart(2, "0");
  const seconds = String(date.getUTCSeconds()).padStart(2, "0");
  return `${year}-${month}-${day} ${hours}:${minutes}:${seconds} UTC`;
}

export function formatAgeSeconds(ageSeconds: number | null): string {
  if (ageSeconds === null || ageSeconds < 0) {
    return "N/A";
  }
  if (ageSeconds < 60) {
    return `${ageSeconds}s`;
  }
  const minutes = Math.floor(ageSeconds / 60);
  const seconds = ageSeconds % 60;
  if (minutes < 60) {
    return `${minutes}m ${seconds}s`;
  }
  const hours = Math.floor(minutes / 60);
  const remMinutes = minutes % 60;
  return `${hours}h ${remMinutes}m`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "N/A";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

// --- Vendors ---

export async function fetchVendors(): Promise<VendorCatalogEntry[]> {
  return apiRequest<VendorCatalogEntry[]>("/api/v1/admin/vendors", {
    method: "GET",
  });
}

// --- Locations (Soft CRUD, no DELETE) ---

export interface FetchLocationsParams {
  status?: LocationStatus;
  type?: LocationType;
  includeArchived?: boolean;
}

export async function fetchLocations(
  params: FetchLocationsParams = {},
): Promise<LocationListResult> {
  const query = buildQuery({
    status: params.status,
    type: params.type,
    include_archived: params.includeArchived,
  });
  return apiRequest<LocationListResult>(`/api/v1/admin/locations${query}`, {
    method: "GET",
  });
}

export async function createLocation(
  payload: LocationCreatePayload,
): Promise<LocationEntity> {
  return apiRequest<LocationEntity>("/api/v1/admin/locations", {
    method: "POST",
    body: payload,
  });
}

export async function updateLocation(
  locationId: string,
  payload: LocationUpdatePayload,
): Promise<LocationEntity> {
  return apiRequest<LocationEntity>(
    `/api/v1/admin/locations/${encodeURIComponent(locationId)}`,
    {
      method: "PATCH",
      body: payload,
    },
  );
}

export async function archiveLocation(
  locationId: string,
  payload: LocationArchivePayload,
): Promise<LocationEntity> {
  return apiRequest<LocationEntity>(
    `/api/v1/admin/locations/${encodeURIComponent(locationId)}/archive`,
    {
      method: "POST",
      body: payload,
    },
  );
}

// --- Access Points (Soft CRUD, no DELETE) ---

export interface FetchAccessPointsParams {
  locationId?: string;
  includeDescendants?: boolean;
  status?: ApStatus;
  adapterFilter?: string;
  includeRetired?: boolean;
}

export async function fetchAccessPoints(
  params: FetchAccessPointsParams = {},
): Promise<AccessPointView[]> {
  const query = buildQuery({
    location_id: params.locationId,
    include_descendants: params.includeDescendants,
    status: params.status,
    vendor_code: params.adapterFilter,
    include_retired: params.includeRetired,
  });
  return apiRequest<AccessPointView[]>(`/api/v1/admin/access-points${query}`, {
    method: "GET",
  });
}

export async function fetchAccessPoint(apId: string): Promise<AccessPointView> {
  return apiRequest<AccessPointView>(
    `/api/v1/admin/access-points/${encodeURIComponent(apId)}`,
    {
      method: "GET",
    },
  );
}

export async function createAccessPoint(
  payload: AccessPointCreatePayload,
): Promise<AccessPointView> {
  return apiRequest<AccessPointView>("/api/v1/admin/access-points", {
    method: "POST",
    body: payload,
  });
}

export async function updateAccessPoint(
  apId: string,
  payload: AccessPointUpdatePayload,
): Promise<AccessPointView> {
  return apiRequest<AccessPointView>(
    `/api/v1/admin/access-points/${encodeURIComponent(apId)}`,
    {
      method: "PATCH",
      body: payload,
    },
  );
}

export async function retireAccessPoint(
  apId: string,
  payload: AccessPointRetirePayload,
): Promise<AccessPointView> {
  return apiRequest<AccessPointView>(
    `/api/v1/admin/access-points/${encodeURIComponent(apId)}/retire`,
    {
      method: "POST",
      body: payload,
    },
  );
}

// --- RADIUS Observation & Sessions ---

export interface FetchApSessionsParams {
  lifecycleState?: SessionLifecycleState;
  observationState?: SessionObservationState;
  limit?: number;
  offset?: number;
}

export async function fetchAccessPointSessions(
  apId: string,
  params: FetchApSessionsParams = {},
): Promise<ApSessionsPage> {
  const query = buildQuery({
    lifecycle_state: params.lifecycleState,
    observation_state: params.observationState,
    limit: params.limit,
    offset: params.offset,
  });
  return apiRequest<ApSessionsPage>(
    `/api/v1/admin/access-points/${encodeURIComponent(apId)}/sessions${query}`,
    {
      method: "GET",
    },
  );
}
