import { PendingModuleNotice } from "@/components/shell/PendingModuleNotice";

export default function RedirectsPage() {
  return (
    <PendingModuleNotice
      title="Redirects & Allowlists"
      description="Remote post-connect redirect revisions and separated HTTPS grant/landing allowlists."
      ownerTask="CP2-08"
      requiredPermission="campaign.manage"
    />
  );
}
