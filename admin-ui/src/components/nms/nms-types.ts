export type LocationType = "SITE" | "BUILDING" | "FLOOR" | "ZONE";

export type LocationStatus = "ACTIVE" | "INACTIVE" | "ARCHIVED";

export const LOCATION_TYPES: readonly LocationType[] = [
  "SITE",
  "BUILDING",
  "FLOOR",
  "ZONE",
];

export const LOCATION_TYPE_RANK: Record<LocationType, number> = {
  SITE: 0,
  BUILDING: 1,
  FLOOR: 2,
  ZONE: 3,
};

export interface LocationEntity {
  location_id: string;
  tenant_id: string;
  parent_id: string | null;
  location_code: string;
  name: string;
  type: LocationType;
  address: string | null;
  city_code: string | null;
  region_code: string | null;
  geo_lat: string | number | null;
  geo_lng: string | number | null;
  timezone: string | null;
  status: LocationStatus;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface LocationTreeNode extends LocationEntity {
  children: LocationTreeNode[];
}

export interface LocationListResult {
  items: LocationEntity[];
  tree: LocationTreeNode[];
  total: number;
}

export interface LocationCreatePayload {
  parent_id: string | null;
  location_code: string;
  name: string;
  type: LocationType;
  address?: string | null;
  city_code?: string | null;
  region_code?: string | null;
  geo_lat?: string | number | null;
  geo_lng?: string | number | null;
  timezone?: string | null;
  status?: Exclude<LocationStatus, "ARCHIVED">;
  snapshot_ref?: string | null;
}

export interface LocationUpdatePayload {
  row_version: number;
  parent_id?: string | null;
  location_code?: string;
  name?: string;
  type?: LocationType;
  address?: string | null;
  city_code?: string | null;
  region_code?: string | null;
  geo_lat?: string | number | null;
  geo_lng?: string | number | null;
  timezone?: string | null;
  status?: LocationStatus;
  snapshot_ref?: string | null;
}

export interface LocationArchivePayload {
  row_version: number;
  reason?: string | null;
  snapshot_ref?: string | null;
}

export type ApStatus = "ACTIVE" | "INACTIVE" | "MAINTENANCE" | "RETIRED";

export type ApHealthState = "HEALTHY" | "DEGRADED" | "OFFLINE" | "UNKNOWN";

export type CapabilityState = "SUPPORTED" | "UNSUPPORTED" | "UNKNOWN";

export type GrantMethod = "HTML_FORM_POST" | "HTTP_REDIRECT" | "RADIUS_AUTH";

export const TIER2_CONTROL_OPS = [
  "discover",
  "provision",
  "readback",
  "disconnect_session",
  "apply_policy",
] as const;

export type Tier2ControlOp = (typeof TIER2_CONTROL_OPS)[number];

export interface CapabilityMatrixView {
  vendor_code: string;
  adapter_version: string;
  tier1: Record<string, CapabilityState>;
  tier2: Record<string, CapabilityState>;
  grant_methods: GrantMethod[];
  tier2_actions_enabled: Record<string, boolean>;
  manual_runbook_required: boolean;
  runbook_ref: string;
  notes: string;
}

export interface VendorCatalogEntry {
  vendor_code: string;
  adapter_version: string;
  tier1: Record<string, CapabilityState>;
  tier2: Record<string, CapabilityState>;
  grant_methods: GrantMethod[];
  tier2_actions_enabled: Record<string, boolean>;
  manual_runbook_required: boolean;
  runbook_ref: string;
  notes: string;
}

export interface ApObservationSummary {
  health_state: ApHealthState;
  telemetry_capability_state: CapabilityState;
  last_observed_at: string | null;
}

export interface AccessPointView {
  ap_id: string;
  tenant_id: string;
  location_id: string;
  vendor_code: string;
  model_code: string | null;
  ap_identifier: string;
  ap_mac_hash_masked: string | null;
  has_ap_mac_hash: boolean;
  ssid_map: Record<string, string>;
  allowed_grant_hosts_json: string[];
  adapter_version: string | null;
  health_state: ApHealthState;
  telemetry_capability_state: CapabilityState;
  last_observed_at: string | null;
  status: ApStatus;
  capability_matrix: CapabilityMatrixView;
  capability_profile_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface AccessPointCreatePayload {
  location_id: string;
  vendor_code: string;
  model_code?: string | null;
  ap_identifier: string;
  ap_mac?: string | null;
  ssid_map: Record<string, string>;
  allowed_grant_hosts_json: string[];
  status?: Exclude<ApStatus, "RETIRED">;
  snapshot_ref?: string | null;
}

export interface AccessPointUpdatePayload {
  row_version: number;
  location_id?: string;
  vendor_code?: string;
  model_code?: string | null;
  ap_identifier?: string;
  ap_mac?: string | null;
  ssid_map?: Record<string, string>;
  allowed_grant_hosts_json?: string[];
  status?: ApStatus;
  snapshot_ref?: string | null;
}

export interface AccessPointRetirePayload {
  row_version: number;
  reason?: string | null;
  snapshot_ref?: string | null;
}

export type SessionLifecycleState = "PENDING" | "ACTIVE" | "ENDED" | "FAILED";

export type SessionObservationState = "FRESH" | "STALE" | "UNKNOWN";

export interface ApSessionView {
  session_id: string;
  attempt_id: string;
  ap_id: string;
  external_session_id: string | null;
  lifecycle_state: SessionLifecycleState;
  observation_state: SessionObservationState;
  stored_observation_state: SessionObservationState;
  started_at: string | null;
  ended_at: string | null;
  last_observed_at: string | null;
  observation_age_seconds: number | null;
  end_reason: string | null;
  bytes_in: number;
  bytes_out: number;
  created_at: string;
  updated_at: string;
}

export interface ApSessionsPage {
  ap_id: string;
  tenant_id: string;
  ap_observation: ApObservationSummary;
  stale_threshold_seconds: number;
  data_as_of: string;
  total: number;
  limit: number;
  offset: number;
  items: ApSessionView[];
}
