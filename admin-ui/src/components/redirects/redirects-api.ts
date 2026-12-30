import { apiRequest } from "@/lib/api-client";
import type {
  CampaignRevisionView,
  CampaignSummaryView,
  DualAllowlistView,
  RedirectAllowlistUpdatePayload,
  RedirectAllowlistView,
  RedirectRevisionPayload,
  RedirectRevisionResult,
} from "@/components/redirects/redirects-types";

export async function fetchCampaigns(): Promise<CampaignSummaryView[]> {
  return apiRequest<CampaignSummaryView[]>("/api/v1/admin/campaigns", {
    method: "GET",
  });
}

export async function fetchCampaignRevisions(
  campaignId: string,
): Promise<CampaignRevisionView[]> {
  return apiRequest<CampaignRevisionView[]>(
    `/api/v1/admin/campaigns/${encodeURIComponent(campaignId)}/revisions`,
    {
      method: "GET",
    },
  );
}

export async function publishRedirectRevision(
  campaignId: string,
  payload: RedirectRevisionPayload,
): Promise<RedirectRevisionResult> {
  return apiRequest<RedirectRevisionResult>(
    `/api/v1/admin/campaigns/${encodeURIComponent(campaignId)}/redirect-revision`,
    {
      method: "POST",
      body: payload,
    },
  );
}

export async function fetchDualAllowlists(): Promise<DualAllowlistView> {
  return apiRequest<DualAllowlistView>("/api/v1/admin/allowlists", {
    method: "GET",
  });
}

export async function updateRedirectAllowlist(
  payload: RedirectAllowlistUpdatePayload,
): Promise<RedirectAllowlistView> {
  return apiRequest<RedirectAllowlistView>(
    "/api/v1/admin/allowlists/redirect-hosts",
    {
      method: "PUT",
      body: payload,
    },
  );
}
