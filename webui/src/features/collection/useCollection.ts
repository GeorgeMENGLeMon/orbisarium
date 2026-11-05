import { useCallback, useEffect, useRef, useState } from "react";
import type { CollectionClient, CollectionSnapshot } from "../../api/collectionTypes";

export function useCollection(client?: CollectionClient) {
  const [snapshot, setSnapshot] = useState<CollectionSnapshot | null>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const generation = useRef(0);
  const writing = useRef(false);
  const reload = useCallback(async () => {
    if (!client) return;
    const version = ++generation.current;
    try {
      const result = await client.get();
      if (version === generation.current) { setSnapshot(result); setError(""); }
    } catch (e) {
      if (version === generation.current) setError(e instanceof Error ? e.message : String(e));
    }
  }, [client]);
  useEffect(() => {
    void reload();
    return () => { generation.current++; };
  }, [reload]);
  const active = ["queued", "running", "cancelling", "cancel_requested"].includes(snapshot?.job?.status ?? "");
  useEffect(() => {
    if (!active || pending || error) return;
    const timer = setTimeout(() => void reload(), 2000);
    return () => clearTimeout(timer);
  }, [snapshot, pending, active, error, reload]);
  async function command(action: (api: CollectionClient) => Promise<unknown>) {
    if (!client || writing.current) return;
    writing.current = true;
    generation.current++;
    setPending(true);
    try {
      await action(client);
      await reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      writing.current = false;
      setPending(false);
    }
  }
  return { snapshot: client ? snapshot : null, active, pending, error, reload, command };
}
export type CollectionState = ReturnType<typeof useCollection>;
