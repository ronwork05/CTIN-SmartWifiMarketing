import type { ReactNode } from "react";
import { AuthGuard } from "@/components/auth/AuthGuard";
import { AdminShell } from "@/components/shell/AdminShell";

export default function ProtectedLayout({ children }: { children: ReactNode }) {
  return (
    <AuthGuard>
      <AdminShell>{children}</AdminShell>
    </AuthGuard>
  );
}
