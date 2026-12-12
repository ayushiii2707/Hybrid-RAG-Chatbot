import { FileText, RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";
import { memo } from "react";
import type { Message, Source } from "../api/types";
import { OrbitMark } from "../ui/Orbit";
import { CopyButton, Markdown } from "./Markdown";
import type { Phase } from "./useChat";

const PHASES: Partial<Record<Phase, string>> = {
  thinking: "Thinking…",
  searching: "Searching your documents…",
  stopping: "Stopping…",
};

interface Props {
  message: Message;
  phase: Phase | null;
  canRegenerate: boolean;
  onRegenerate: () => void;
  onRate: (id: string, feedback: 1 | -1 | null) => void;
  onSource: (source: Source) => void;
}

export const MessageView = memo(function MessageView({
  message,
  phase,
  canRegenerate,
  onRegenerate,
  onRate,
  onSource,
}: Props) {
  if (message.role === "user") {
    return (
      <article className="message message-user" aria-label="You">
        {message.content}
      </article>
    );
  }
  const streaming = message.status === "streaming";
  return (
    <article className="message message-assistant" aria-label="Relatus" aria-busy={streaming}>
      <div className="message-mark">
        <OrbitMark moving={streaming} />
      </div>
      <div className="message-body">
        {streaming && !message.content ? (
          <p className="thinking">{(phase && PHASES[phase]) ?? "Thinking…"}</p>
        ) : (
          <Markdown content={message.content} sources={message.citations} onSource={onSource} />
        )}
        {message.status === "stopped" && <p className="muted small">You stopped this answer.</p>}
        {message.status === "failed" && <p className="muted small">This answer is incomplete.</p>}
        {!streaming && (
          <>
            {message.citations.length > 0 && (
              <ul className="source-chips" aria-label="Sources">
                {message.citations.map((source) => (
                  <li key={source.number}>
                    <button type="button" className="chip" onClick={() => onSource(source)}>
                      <FileText aria-hidden />
                      <span className="chip-number">{source.number}</span>
                      <span className="truncate">{source.title}</span>
                      {source.page && <span className="muted">p. {source.page}</span>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="message-actions">
              <CopyButton label="Copy answer" text={() => message.content} />
              <button
                type="button"
                className="icon-button icon-button-small"
                aria-label="Good answer"
                title="Good answer"
                aria-pressed={message.feedback === 1}
                onClick={() => onRate(message.id, message.feedback === 1 ? null : 1)}
              >
                <ThumbsUp aria-hidden />
              </button>
              <button
                type="button"
                className="icon-button icon-button-small"
                aria-label="Bad answer"
                title="Bad answer"
                aria-pressed={message.feedback === -1}
                onClick={() => onRate(message.id, message.feedback === -1 ? null : -1)}
              >
                <ThumbsDown aria-hidden />
              </button>
              {canRegenerate && (
                <button
                  type="button"
                  className="icon-button icon-button-small"
                  aria-label="Answer again"
                  title="Answer again"
                  onClick={onRegenerate}
                >
                  <RefreshCw aria-hidden />
                </button>
              )}
              {message.citations.length === 0 && message.status === "complete" && (
                <span className="muted small">No document sources used</span>
              )}
            </div>
          </>
        )}
      </div>
    </article>
  );
});
