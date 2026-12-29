import type { ReactNode } from "react";
import { SessionGate } from "@/features/auth/session-gate";
import { StoreProvider } from "@/lib/redux/provider";

export default function DashboardLayout({ children }: { children: ReactNode }) {
  return (
    <StoreProvider>
      <SessionGate>{children}</SessionGate>
    </StoreProvider>
  );
}
