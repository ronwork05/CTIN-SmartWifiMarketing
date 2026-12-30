import type { AdminSessionProfile } from "@/lib/types";

export interface NavItem {
  href: string;
  label: string;
  description: string;
  requiredPermission?: string;
}

/**
 * Strictly CP2-0 NMS navigation items. Zero CP3 Analytics, Lead CRM, or Campaign Builder routes.
 */
export const NAV_ITEMS: readonly NavItem[] = [
  {
    href: "/",
    label: "Overview",
    description: "Session context & NMS control plane status",
  },
  {
    href: "/locations",
    label: "Locations",
    requiredPermission: "nms.view",
    description: "Location hierarchy with optimistic lock (CP2-05)",
  },
  {
    href: "/access-points",
    label: "Access Points",
    requiredPermission: "nms.view",
    description: "AP inventory, capability matrix & RADIUS sessions (CP2-05)",
  },
  {
    href: "/redirects",
    label: "Redirects & Allowlists",
    requiredPermission: "campaign.manage",
    description: "Post-connect redirect & dual allowlists (CP2-08)",
  },
  {
    href: "/audit-logs",
    label: "Audit Logs",
    requiredPermission: "audit.view",
    description: "Masked append-only audit trail (CP2-08)",
  },
];

/**
 * Sanitize redirect target to prevent Open Redirect attacks on `?next=`.
 */
export function sanitizeNextPath(raw: string | null | undefined): string {
  if (!raw || typeof raw !== "string") {
    return "/";
  }
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//")) {
    return "/";
  }
  if (trimmed.includes("\\") || trimmed.includes("\r") || trimmed.includes("\n")) {
    return "/";
  }
  const pathOnly = trimmed.split("?")[0] ?? trimmed;
  if (pathOnly === "/login" || pathOnly.startsWith("/login/")) {
    return "/";
  }
  if (pathOnly === "/api" || pathOnly.startsWith("/api/")) {
    return "/";
  }
  return trimmed;
}

export function hasPermission(
  session: AdminSessionProfile | null,
  permission?: string,
): boolean {
  if (!permission) {
    return true;
  }
  if (!session) {
    return false;
  }
  return session.permissions.includes(permission);
}
