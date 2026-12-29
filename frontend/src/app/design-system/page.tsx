import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { DesignSystemPreview } from "@/components/ui/design-system-preview";

export const metadata: Metadata = {
  title: "Design system preview | OPV AI Connect",
  description:
    "Development-only reference for OPV AI Connect design tokens and UI.",
  robots: { index: false, follow: false },
};

export default function DesignSystemPage() {
  if (process.env.NODE_ENV === "production") {
    notFound();
  }

  return <DesignSystemPreview />;
}
