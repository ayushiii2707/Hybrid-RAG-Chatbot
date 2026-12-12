import { ArrowUp, ChevronDown, FileText, Globe, Paperclip, Sparkles, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { LucideIcon } from "lucide-react";
import type { Mode } from "../api/types";

const MODES: Record<Mode, { icon: LucideIcon; label: string; hint: string }> = {
  auto: { icon: Sparkles, label: "Auto", hint: "Uses your documents when they help" },
  documents: { icon: FileText, label: "Documents only", hint: "Answers only from your documents" },
  general: { icon: Globe, label: "General", hint: "Ignores your documents" },
};
const MAX_CHARS = 8000;

interface Props {
  busy: boolean;
  stopping: boolean;
  mode: Mode;
  onMode: (mode: Mode) => void;
  /** Resolves to false when the server did not accept the message. */
  onSend: (text: string) => Promise<boolean>;
  onStop: () => void;
  onAttach: () => void;
}

export function Composer({ busy, stopping, mode, onMode, onSend, onStop, onAttach }: Props) {
  const [text, setText] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const box = input.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;
  }, [text]);

  const send = async () => {
    const content = text.trim();
    if (!content || busy) return;
    setText("");
    if (!(await onSend(content))) setText((typed) => typed || content);
    input.current?.focus();
  };

  const ModeIcon = MODES[mode].icon;
  return (
    <form
      className="composer"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <textarea
        ref={input}
        rows={1}
        value={text}
        maxLength={MAX_CHARS}
        placeholder="Ask anything"
        aria-label="Message"
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          // Enter also confirms a word in Japanese or Chinese input, which must not send.
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void send();
          }
        }}
      />
      <div className="composer-bar">
        <button
          type="button"
          className="icon-button"
          onClick={onAttach}
          aria-label="Add documents"
          title="Add documents"
        >
          <Paperclip aria-hidden />
        </button>
        <label className="mode">
          <span className="sr-only">Answer from</span>
          <span className="mode-pill">
            <ModeIcon aria-hidden />
            <select
              value={mode}
              title={MODES[mode].hint}
              onChange={(event) => onMode(event.target.value as Mode)}
            >
              {Object.entries(MODES).map(([value, { label }]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <ChevronDown aria-hidden />
          </span>
          <span className="muted small mode-hint">{MODES[mode].hint}</span>
        </label>
        {busy ? (
          <button
            type="button"
            className="send-button"
            onClick={onStop}
            disabled={stopping}
            aria-label="Stop answering"
            title="Stop answering"
          >
            <Square aria-hidden fill="currentColor" />
          </button>
        ) : (
          <button
            type="submit"
            className="send-button"
            disabled={!text.trim()}
            aria-label="Send message"
            title="Send message"
          >
            <ArrowUp aria-hidden />
          </button>
        )}
      </div>
    </form>
  );
}
