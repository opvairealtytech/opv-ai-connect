"use client";

import { useEffect, useRef, useState } from "react";
import { workspaceApi, workspaceError, type Workspace } from "./workspace-api";

function merge(current: Workspace[], next: Workspace[]) {
  const result = new Map(current.map((item) => [item.id, item]));
  for (const item of next) result.set(item.id, item);
  return [...result.values()];
}

export function useWorkspaces(token: string | null) {
  const [items, setItems] = useState<Workspace[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [initialFailed, setInitialFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const retry = useRef<{ name: string; key: string } | null>(null);
  const pending = useRef(false);
  const generation = useRef(0);

  useEffect(() => {
    if (!token) return;
    const gen = generation;
    const current = ++gen.current;
    pending.current = true;
    workspaceApi.list(token).then((page) => {
      if (current !== gen.current) return;
      setItems(page.items);
      setSelectedId((previous) => page.items.some((item) => item.id === previous) ? previous : page.items[0]?.id ?? "");
      setNextOffset(page.next_offset);
      setInitialFailed(false);
      setError("");
      setLoaded(true);
      pending.current = false;
      setBusy(false);
    }).catch((error: unknown) => {
      if (current !== gen.current) return;
      setItems([]);
      setSelectedId("");
      setNextOffset(null);
      setInitialFailed(true);
      setError(workspaceError(error));
      setLoaded(true);
      pending.current = false;
      setBusy(false);
    });
    return () => {
      gen.current++;
      pending.current = false;
    };
  }, [token]);

  async function load(offset = 0): Promise<boolean> {
    if (!token || pending.current) return false;
    pending.current = true;
    const current = generation.current;
    setBusy(true);
    setError("");
    try {
      const page = await workspaceApi.list(token, offset);
      if (current !== generation.current) return false;
      setItems((previous) => offset === 0 ? page.items : merge(previous, page.items));
      if (offset === 0) {
        setSelectedId((previous) => page.items.some((item) => item.id === previous) ? previous : page.items[0]?.id ?? "");
        setInitialFailed(false);
        setLoaded(true);
      }
      setNextOffset(page.next_offset);
      return true;
    } catch (error) {
      if (current === generation.current) setError(workspaceError(error));
      return false;
    } finally {
      if (current === generation.current) {
        pending.current = false;
        setBusy(false);
      }
    }
  }

  function select(id: string): boolean {
    if (!token || pending.current || !items.some((item) => item.id === id)) return false;
    setSelectedId(id);
    return true;
  }

  async function create(name: string): Promise<boolean> {
    const normalized = name.trim();
    if (!token || pending.current || !loaded || initialFailed || !normalized || normalized.length > 120) return false;
    pending.current = true;
    const current = generation.current;
    setBusy(true);
    setError("");
    try {
      const key = retry.current?.name === normalized ? retry.current.key : crypto.randomUUID();
      retry.current = { name: normalized, key };
      const result = await workspaceApi.create(token, normalized, key);
      if (current !== generation.current) return false;
      setItems((previous) => merge(previous, [result]));
      setSelectedId(result.id);
      retry.current = null;
      return true;
    } catch (error) {
      if (current === generation.current) setError(workspaceError(error));
      return false;
    } finally {
      if (current === generation.current) {
        pending.current = false;
        setBusy(false);
      }
    }
  }

  return {
    items,
    workspace: token ? items.find((item) => item.id === selectedId) ?? null : null,
    nextOffset,
    loaded: !!token && loaded,
    initialFailed,
    busy,
    error,
    select,
    load,
    create,
  };
}

export type WorkspaceManager = ReturnType<typeof useWorkspaces>;
