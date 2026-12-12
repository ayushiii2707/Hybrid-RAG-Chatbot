import { FolderPlus, RotateCw, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../api/client";
import type { Collection, DocumentInfo, User } from "../api/types";
import { ConfirmButton } from "../ui/ConfirmButton";
import { Dialog } from "../ui/Dialog";
import { MAX_MB, useDocuments } from "./useDocuments";

const TYPES = ".pdf,.docx,.txt,.md,.html,.csv,.png,.jpg,.jpeg";

function size(bytes: number): string {
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function statusText(document: DocumentInfo): string {
  switch (document.status) {
    case "queued":
      return "Waiting to be read";
    case "processing":
      return "Reading…";
    case "failed":
      return document.error ?? "This file could not be read.";
    case "ready":
      return document.page_count > 1
        ? `Ready · ${document.page_count} pages · ${size(document.size_bytes)}`
        : `Ready · ${size(document.size_bytes)}`;
  }
}

export function DocumentsDialog({ user, onClose }: { user: User; onClose: () => void }) {
  const { collections, documents, errors, uploading, upload, change } = useDocuments();
  const [chosen, setChosen] = useState("");
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const mine = collections.filter((collection) => collection.is_mine);
  const target = mine.find((collection) => collection.id === chosen) ?? mine[0];

  const add = (files: FileList | null) => {
    // Before the list has loaded there is no target yet; the server then picks the default collection.
    if (files?.length) void upload(files, target?.id);
  };

  const createCollection = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const name = String(new FormData(form).get("name")).trim();
    if (!name) return;
    void change(async () => {
      const created = await api<Collection>("/collections", { method: "POST", body: { name } });
      setChosen(created.id);
      form.reset();
    });
  };

  return (
    <Dialog title="Documents" onClose={onClose} wide>
      {/* Dropping is a shortcut; the button below does the same for keyboards and touch. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        className="dropzone"
        role="group"
        aria-label="Add files"
        data-dragging={dragging}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          add(event.dataTransfer.files);
        }}
      >
        <Upload aria-hidden />
        <p>Drop files here, or choose them from your device.</p>
        <p className="muted small">
          PDF, Word, text, Markdown, HTML, CSV or pictures, up to {MAX_MB} MB.
        </p>
        <div className="row">
          {mine.length > 1 && (
            <select
              aria-label="Add to collection"
              value={target?.id}
              onChange={(event) => setChosen(event.target.value)}
            >
              {mine.map((collection) => (
                <option key={collection.id} value={collection.id}>
                  {collection.name}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            className="button button-primary"
            disabled={uploading > 0}
            onClick={() => input.current?.click()}
          >
            {uploading > 0 ? `Uploading ${uploading}…` : "Choose files"}
          </button>
        </div>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={TYPES}
          data-testid="file-input"
          onChange={(event) => {
            add(event.target.files);
            event.target.value = "";
          }}
        />
      </div>

      <div role="alert">
        {errors.map((error) => (
          <p key={error} className="error">
            {error}
          </p>
        ))}
      </div>

      {documents === null && errors.length === 0 && <p className="muted">Loading…</p>}
      {collections.map((collection) => {
        const inside = documents?.filter((d) => d.collection_id === collection.id) ?? [];
        return (
          <section key={collection.id} className="collection" aria-label={collection.name}>
            <header className="row">
              <h3 className="truncate">{collection.name}</h3>
              {collection.is_shared && <span className="badge">Shared with everyone</span>}
              <span className="spacer" />
              {collection.is_mine && user.role === "admin" && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={collection.is_shared}
                    onChange={(event) => {
                      const is_shared = event.target.checked;
                      void change(() =>
                        api(`/collections/${collection.id}/sharing`, {
                          method: "PUT",
                          body: { is_shared },
                        }),
                      );
                    }}
                  />
                  Share
                </label>
              )}
              {collection.is_mine && mine.length > 1 && (
                <ConfirmButton
                  label={`Delete collection ${collection.name}`}
                  confirm="Delete with its files"
                  onConfirm={() =>
                    void change(() => api(`/collections/${collection.id}`, { method: "DELETE" }))
                  }
                >
                  <Trash2 aria-hidden />
                </ConfirmButton>
              )}
            </header>
            {documents && inside.length === 0 && <p className="muted small">No files yet.</p>}
            <ul className="documents">
              {inside.map((document) => (
                <li key={document.id} className="row">
                  <div className="document-text">
                    <span className="truncate" title={document.filename}>
                      {document.filename}
                    </span>
                    <small
                      className={document.status === "failed" ? "error" : "muted"}
                      data-status={document.status}
                    >
                      {statusText(document)}
                    </small>
                  </div>
                  {collection.is_mine && document.status === "failed" && (
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Read ${document.filename} again`}
                      title="Try again"
                      onClick={() =>
                        void change(() =>
                          api(`/documents/${document.id}/retry`, { method: "POST" }),
                        )
                      }
                    >
                      <RotateCw aria-hidden />
                    </button>
                  )}
                  {collection.is_mine && (
                    <ConfirmButton
                      label={`Delete ${document.filename}`}
                      confirm="Delete"
                      onConfirm={() =>
                        void change(() => api(`/documents/${document.id}`, { method: "DELETE" }))
                      }
                    >
                      <Trash2 aria-hidden />
                    </ConfirmButton>
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}

      <form className="row new-collection" onSubmit={createCollection}>
        <input
          name="name"
          placeholder="New collection"
          aria-label="New collection name"
          maxLength={120}
        />
        <button type="submit" className="button">
          <FolderPlus aria-hidden /> Create
        </button>
      </form>
    </Dialog>
  );
}
