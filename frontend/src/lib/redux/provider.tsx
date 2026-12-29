"use client";

import { useEffect, useSyncExternalStore, type ReactNode } from "react";
import { Provider } from "react-redux";
import { makeStore, type AppStore } from "./store";

let browserStore: AppStore | undefined;
const storeListeners = new Set<() => void>();

function subscribeToStore(listener: () => void) {
  storeListeners.add(listener);
  return () => storeListeners.delete(listener);
}

function getBrowserStoreSnapshot() {
  return browserStore ?? null;
}

function getServerStoreSnapshot() {
  return null;
}

function initializeBrowserStore() {
  if (!browserStore) {
    browserStore = makeStore();
    storeListeners.forEach((listener) => listener());
  }
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const store = useSyncExternalStore(
    subscribeToStore,
    getBrowserStoreSnapshot,
    getServerStoreSnapshot,
  );
  useEffect(initializeBrowserStore, []);

  if (!store) {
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
        Loading OPV AI Connect…
      </div>
    );
  }

  return <Provider store={store}>{children}</Provider>;
}
