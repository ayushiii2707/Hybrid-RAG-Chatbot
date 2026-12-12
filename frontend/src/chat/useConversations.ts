import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { Conversation } from "../api/types";

/** The list in the sidebar, filtered by the search text. */
export function useConversations() {
  const [items, setItems] = useState<Conversation[]>([]);
  const [search, setSearch] = useState("");

  const load = useCallback(
    (signal?: { cancelled: boolean }) =>
      api<Conversation[]>(`/conversations?search=${encodeURIComponent(search)}`)
        .then((found) => {
          if (!signal?.cancelled) setItems(found);
        })
        .catch(() => undefined),
    [search],
  );

  useEffect(() => {
    const signal = { cancelled: false };
    const timer = setTimeout(() => void load(signal), search ? 200 : 0);
    return () => {
      signal.cancelled = true;
      clearTimeout(timer);
    };
  }, [load, search]);

  return { items, search, setSearch, reload: load };
}
