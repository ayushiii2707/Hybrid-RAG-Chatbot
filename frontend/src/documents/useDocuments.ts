import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { Collection, DocumentInfo } from "../api/types";
import { errorText } from "../ui/errorText";

// Keep the same as the server's MAX_UPLOAD_MB.
export const MAX_MB = Number(import.meta.env.VITE_MAX_UPLOAD_MB ?? 20);

export function useDocuments() {
  const [collections, setCollections] = useState<Collection[]>([]);
  const [documents, setDocuments] = useState<DocumentInfo[] | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [uploading, setUploading] = useState(0);

  const reload = useCallback(
    () =>
      // Collections first: the first request creates a new user's default collection.
      api<Collection[]>("/collections")
        .then(async (found) => {
          const listed = await api<DocumentInfo[]>("/documents");
          setCollections(found);
          setDocuments(listed);
        })
        .catch((error: unknown) => setErrors([errorText(error)])),
    [],
  );

  useEffect(() => void reload(), [reload]);

  // The list is checked again while something is still being read.
  const pending = documents?.some((d) => d.status === "queued" || d.status === "processing");
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(() => void reload(), 1500);
    return () => clearTimeout(timer);
  }, [pending, documents, reload]);

  const change = async (work: () => Promise<unknown>) => {
    setErrors([]);
    try {
      await work();
    } catch (error) {
      setErrors([errorText(error)]);
    }
    await reload();
  };

  const upload = async (files: Iterable<File>, collectionId?: string) => {
    const list = [...files];
    setErrors([]);
    setUploading(list.length);
    for (const file of list) {
      const form = new FormData();
      form.set("file", file);
      if (collectionId) form.set("collection_id", collectionId);
      try {
        // Some hosts cut off large uploads before the server can explain the limit.
        if (file.size > MAX_MB * 1024 * 1024) throw new Error(`Files can be at most ${MAX_MB} MB.`);
        await api("/documents", { method: "POST", body: form });
      } catch (error) {
        setErrors((shown) => [...shown, `${file.name}: ${errorText(error)}`]);
      }
      setUploading((count) => count - 1);
      await reload();
    }
  };

  return { collections, documents, errors, uploading, upload, change };
}
