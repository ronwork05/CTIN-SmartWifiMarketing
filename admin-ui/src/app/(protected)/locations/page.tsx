import { PendingModuleNotice } from "@/components/shell/PendingModuleNotice";

export default function LocationsPage() {
  return (
    <PendingModuleNotice
      title="Locations"
      description="Soft CRUD location hierarchy (Site, Building, Floor, Zone) with optimistic locking."
      ownerTask="CP2-05"
      requiredPermission="nms.view"
    />
  );
}
