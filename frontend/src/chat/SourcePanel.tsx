import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import type { Source } from "../api/types";

/** Shows the passage behind a citation, beside the chat on wide screens and over it on narrow ones. */
export function SourcePanel({ source, onClose }: { source: Source; onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const before = document.activeElement;
    close.current?.focus();
    return () => {
      if (before instanceof HTMLElement && before.isConnected) before.focus();
    };
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <aside className="source-panel" aria-label={`Source ${source.number}`}>
      <header>
        <span className="citation" aria-hidden>
          {source.number}
        </span>
        <h2 className="truncate" title={source.title}>
          {source.title}
        </h2>
        <button
          ref={close}
          type="button"
          className="icon-button"
          onClick={onClose}
          aria-label="Close source"
        >
          <X aria-hidden />
        </button>
      </header>
      <p className="muted small">
        {[source.page && `Page ${source.page}`, source.section].filter(Boolean).join(" · ")}
      </p>
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <blockquote tabIndex={0}>{source.excerpt}</blockquote>
    </aside>
  );
}
