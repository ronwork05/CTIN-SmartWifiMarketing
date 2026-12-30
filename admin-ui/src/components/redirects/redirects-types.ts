import type { ApStatus } from "@/components/nms/nms-types";

export type CampaignStatus = "DRAFT" | "ACTIVE" | "PAUSED" | "ARCHIVED";
export type CampaignRevisionStatus = "DRAFT" | "PUBLISHED" | "ARCHIVED";

export interface CampaignRevisionView {
  revision_id: string;
  campaign_id: string;
  revision_no: number;
  status: CampaignRevisionStatus;
  priority: number;
  activated_at: string | null;
  redirect_after_connect: string | null;
  flow_type: string | null;
  target_scope_json: Record<string, unknown>;
  created_at: string;
}

export interface CampaignSummaryView {
  campaign_id: string;
  tenant_id: string;
  name: string;
  is_default: boolean;
  status: CampaignStatus;
  active_revision_id: string | null;
  active_revision_no: number | null;
  redirect_after_connect: string | null;
  flow_type: string | null;
  target_scope_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface RedirectRevisionResult {
  campaign: CampaignSummaryView;
  revision: CampaignRevisionView;
  previous_revision_id: string | null;
  previous_revision_no: number | null;
}

export interface RedirectAllowlistView {
  tenant_id: string;
  allowed_redirect_hosts: string[];
  source: "env_default" | "tenant_override";
  updated_at: string | null;
}

export interface ApGrantAllowlistSummary {
  ap_id: string;
  location_id: string;
  ap_identifier: string;
  vendor_code: string;
  status: ApStatus;
  row_version: number;
  allowed_grant_hosts_json: string[];
  ssid_map: Record<string, string>;
}

export interface DualAllowlistView {
  redirect_allowlist: RedirectAllowlistView;
  grant_allowlists: ApGrantAllowlistSummary[];
}

export interface RedirectRevisionPayload {
  row_version: number;
  redirect_after_connect: string;
  snapshot_confirmed: boolean;
  snapshot_ref: string | null;
}

export interface RedirectAllowlistUpdatePayload {
  allowed_redirect_hosts: string[];
  snapshot_confirmed: boolean;
  snapshot_ref: string | null;
}
