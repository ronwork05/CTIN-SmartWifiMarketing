export type AuditOutcome = "SUCCESS" | "DENIED" | "FAILED";

export interface AuditLogEntryView {
  audit_id: string;
  tenant_id: string | null;
  actor_id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  outcome: AuditOutcome;
  snapshot_ref: string | null;
  detail: Record<string, unknown>;
  correlation_id: string | null;
  occurred_at: string;
}

export interface AuditLogPage {
  total: number;
  limit: number;
  offset: number;
  items: AuditLogEntryView[];
}
