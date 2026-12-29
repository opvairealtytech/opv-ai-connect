"use client";

import { useEffect, type ReactNode } from "react";
import { restoreSession } from "@/lib/redux/auth-slice";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";

export function SessionGate({ children }: { children: ReactNode }) {
  const dispatch = useAppDispatch();
  const { sessionChecked, status, user } = useAppSelector(
    (state) => state.auth,
  );

  useEffect(() => {
    if (!sessionChecked && status === "idle") {
      void dispatch(restoreSession());
    }
  }, [dispatch, sessionChecked, status]);

  if (!sessionChecked && !user) {
    return (
      <div
        aria-busy="true"
        role="status"
        style={{
          display: "grid",
          minHeight: "100svh",
          placeItems: "center",
        }}
      >
        Checking your account…
      </div>
    );
  }

  return children;
}
