import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SystemStatusPanel } from "@/features/system-status/system-status-panel";

export const metadata: Metadata = {
  title: "System status | OPV AI Connect",
  description: "Development-only frontend and API connectivity checks.",
  robots: { index: false, follow: false },
};

export default function SystemStatusPage() {
  if (process.env.NODE_ENV !== "development") {
    notFound();
  }

  return (
    <main className="mx-auto min-h-screen w-full max-w-5xl px-6 py-12 sm:px-10 sm:py-16">
      <p className="text-sm font-medium text-text-secondary">
        OPV AI CONNECT · DEVELOPMENT
      </p>
      <h1 className="mt-3 text-3xl font-semibold tracking-tight text-text-primary sm:text-4xl">
        System status
      </h1>
      <p className="mt-4 max-w-2xl text-base leading-7 text-text-secondary">
        Check the frontend connection to the API and database health endpoint.
        Requests run directly from this browser.
      </p>
      <SystemStatusPanel />
    </main>
  );
}
