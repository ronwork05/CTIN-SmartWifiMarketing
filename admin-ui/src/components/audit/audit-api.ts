import { apiRequest } from "@/lib/api-client";
import type { AuditLogPage, AuditOutcome } from "@/components/audit/audit-types";

export interface FetchAuditLogsParams {
  action?: string;
  resourceType?: string;
  outcome?: AuditOutcome;
  correlationId?: string;
  snapshotOnly?: boolean;
  limit?: number;
  offset?: number;
}

export async function fetchAuditLogs(
  params: FetchAuditLogsParams = {},
): Promise<AuditLogPage> {
  const query = new URLSearchParams();
  if (params.action) query.set("action", params.action);
  if (params.resourceType) query.set("resource_type", params.resourceType);
  if (params.outcome) query.set("outcome", params.outcome);
  if (params.correlationId) query.set("correlation_id", params.correlationId);
  if (params.snapshotOnly) query.set("snapshot_only", "true");
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiRequest<AuditLogPage>(
    `/api/v1/admin/audit-logs${qs ? `?${qs}` : ""}`,
    { method: "GET" },
  );
}
