import { PendingModuleNotice } from "@/components/shell/PendingModuleNotice";

export default function AccessPointsPage() {
  return (
    <PendingModuleNotice
      title="Access Points"
      description="AP inventory, capability truth matrix, manual runbook drawer, and RADIUS session observation."
      ownerTask="CP2-05"
      requiredPermission="nms.view"
    />
  );
}
