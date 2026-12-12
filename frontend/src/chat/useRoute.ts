import { useCallback, useSyncExternalStore } from "react";

const subscribe = (listener: () => void) => {
  window.addEventListener("popstate", listener);
  return () => window.removeEventListener("popstate", listener);
};
const read = () => /^\/c\/([0-9a-f-]{36})$/.exec(location.pathname)?.[1] ?? null;

/** Keeps the open conversation in the address, so reload, back and bookmarks work. */
export function useRoute(): [string | null, (id: string | null, replace?: boolean) => void] {
  const id = useSyncExternalStore(subscribe, read);
  const open = useCallback((next: string | null, replace = false) => {
    if (next === read()) return;
    history[replace ? "replaceState" : "pushState"](null, "", next ? `/c/${next}` : "/");
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, []);
  return [id, open];
}
