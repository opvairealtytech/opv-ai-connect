"use client";

import { useState } from "react";
import { ApiError } from "@/lib/api/errors";
import {
  checkApiHealth,
  checkApiLiveness,
  checkDatabaseConnectivity,
  type HealthCheckResult,
} from "./health-service";

const services = [
  { id: "api", label: "Backend API health", check: checkApiHealth },
  { id: "liveness", label: "Backend liveness", check: checkApiLiveness },
  {
    id: "database",
    label: "MongoDB database connectivity",
    check: checkDatabaseConnectivity,
  },
] as const;

type ServiceId = (typeof services)[number]["id"];
type ServiceState = "idle" | "checking" | HealthCheckResult["state"] | "failed";

interface ServiceStatus {
  state: ServiceState;
  message: string;
  checkedAt?: string;
  durationMs?: number;
}

const stateLabels: Record<ServiceState, string> = {
  idle: "Not checked",
  checking: "Checking",
  healthy: "Healthy",
  disabled: "Disabled",
  unavailable: "Unavailable",
  failed: "Failed",
};

function getSafeErrorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "Connection check failed. Please retry.";
  }

  switch (error.kind) {
    case "configuration":
      return "API address is not configured. Set NEXT_PUBLIC_API_BASE_URL and restart the frontend.";
    case "timeout":
      return "Request timed out. Check the backend and retry.";
    case "network":
      return "Unable to reach the API. Check that the backend is running and allows this frontend origin.";
    case "invalid_response":
      return "The API returned an unexpected response.";
    case "http":
      return `The API returned an error${error.status ? ` (HTTP ${error.status})` : ""}.`;
    case "aborted":
      return "Connection check was cancelled. Please retry.";
  }
}

function formatTimestamp(timestamp: string): string {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  }).format(new Date(timestamp));
}

export function SystemStatusPanel() {
  const [results, setResults] = useState<
    Partial<Record<ServiceId, ServiceStatus>>
  >({});
  const [checkingServices, setCheckingServices] = useState<Set<ServiceId>>(
    new Set(),
  );
  const isChecking = checkingServices.size > 0;

  async function checkService(serviceId: ServiceId) {
    const service = services.find(({ id }) => id === serviceId);

    if (!service) {
      return;
    }

    setCheckingServices((current) => new Set(current).add(serviceId));
    const startedAt = performance.now();

    try {
      const result = await service.check();
      setResults((current) => ({
        ...current,
        [serviceId]: {
          ...result,
          checkedAt: new Date().toISOString(),
          durationMs: performance.now() - startedAt,
        },
      }));
    } catch (error) {
      setResults((current) => ({
        ...current,
        [serviceId]: {
          state: "failed",
          message: getSafeErrorMessage(error),
          checkedAt: new Date().toISOString(),
          durationMs: performance.now() - startedAt,
        },
      }));
    } finally {
      setCheckingServices((current) => {
        const next = new Set(current);
        next.delete(serviceId);
        return next;
      });
    }
  }

  async function checkAllServices() {
    await Promise.all(services.map(({ id }) => checkService(id)));
  }

  return (
    <section aria-labelledby="service-status-heading" className="mt-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2
          className="text-xl font-semibold tracking-tight text-text-primary"
          id="service-status-heading"
        >
          Service checks
        </h2>
        <button
          aria-busy={isChecking}
          className="min-h-11 rounded-lg border border-brand-primary bg-brand-primary px-4 py-2 text-sm font-semibold text-white hover:bg-brand-primary-dark disabled:cursor-not-allowed disabled:opacity-60"
          disabled={isChecking}
          onClick={checkAllServices}
          type="button"
        >
          {isChecking ? "Checking connection..." : "Check Connection"}
        </button>
      </div>

      <ul className="mt-4 divide-y divide-border border-y border-border">
        <li className="grid gap-3 py-5 sm:grid-cols-[minmax(13rem,1fr)_minmax(0,2fr)_auto] sm:items-center">
          <span className="font-medium text-text-primary">
            Frontend running
          </span>
          <div aria-live="polite" className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="size-2.5 rounded-full bg-state-success"
            />
            <span className="text-sm font-medium text-state-success">
              Running
            </span>
          </div>
        </li>
        {services.map(({ id, label }) => {
          const result = results[id];
          const state = checkingServices.has(id)
            ? "checking"
            : (result?.state ?? "idle");
          const message = checkingServices.has(id)
            ? "Checking..."
            : (result?.message ?? "Not checked yet");
          const tone =
            state === "healthy"
              ? "text-state-success"
              : state === "checking"
                ? "text-text-secondary"
                : state === "idle"
                  ? "text-text-secondary"
                  : state === "disabled" || state === "unavailable"
                    ? "text-state-warning"
                    : "text-state-error";
          const dot =
            state === "healthy"
              ? "bg-state-success"
              : state === "checking"
                ? "bg-border-strong"
                : state === "idle"
                  ? "bg-border-strong"
                  : state === "disabled" || state === "unavailable"
                    ? "bg-state-warning"
                    : "bg-state-error";

          return (
            <li
              className="grid gap-3 py-5 sm:grid-cols-[minmax(13rem,1fr)_minmax(0,2fr)_auto] sm:items-center"
              key={id}
            >
              <span className="font-medium text-text-primary">{label}</span>
              <div aria-live="polite" className="min-w-0">
                <p
                  className={`flex items-center gap-2 text-sm font-medium ${tone}`}
                >
                  <span
                    aria-hidden="true"
                    className={`size-2.5 shrink-0 rounded-full ${dot}`}
                  />
                  {stateLabels[state]}
                </p>
                <p className="mt-1 break-words text-sm text-text-secondary">
                  {message}
                </p>
                {result?.checkedAt && (
                  <p className="mt-1 text-xs text-text-secondary">
                    Last checked {formatTimestamp(result.checkedAt)} ·{" "}
                    {result.durationMs?.toFixed(1)} ms
                  </p>
                )}
              </div>
              {result && result.state !== "healthy" && (
                <button
                  className="min-h-10 rounded-lg border border-border-strong bg-white px-3 py-2 text-sm font-semibold text-text-primary hover:bg-background-muted disabled:cursor-not-allowed disabled:opacity-60"
                  disabled={checkingServices.has(id) || isChecking}
                  onClick={() => checkService(id)}
                  type="button"
                >
                  Retry {label}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      <p className="sr-only" role="status">
        {isChecking ? "Service checks in progress." : ""}
      </p>
    </section>
  );
}
