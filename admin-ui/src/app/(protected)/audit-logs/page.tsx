import { PendingModuleNotice } from "@/components/shell/PendingModuleNotice";

export default function AuditLogsPage() {
  return (
    <PendingModuleNotice
      title="Audit Logs"
      description="Read-only masked append-only audit trail including snapshot references."
      ownerTask="CP2-08"
      requiredPermission="audit.view"
    />
  );
}
