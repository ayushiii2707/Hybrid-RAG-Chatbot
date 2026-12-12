import { Check, Copy } from "lucide-react";
import { memo, useRef, useState } from "react";
import type { ComponentPropsWithoutRef } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import type { Source } from "../api/types";
import { rehypeCitations } from "./citations";

export function CopyButton({ text, label }: { text: () => string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text());
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // The browser refused clipboard access; the text can still be selected by hand.
    }
  };
  return (
    <button
      type="button"
      className="icon-button icon-button-small"
      onClick={() => void copy()}
      aria-label={copied ? "Copied" : label}
      title={label}
    >
      {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
    </button>
  );
}

function CodeBlock(props: ComponentPropsWithoutRef<"pre">) {
  const ref = useRef<HTMLPreElement>(null);
  return (
    <div className="code-block">
      <CopyButton label="Copy code" text={() => ref.current?.textContent ?? ""} />
      {/* Long lines scroll sideways, so the block has to be reachable by keyboard. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <pre ref={ref} tabIndex={0}>
        {props.children}
      </pre>
    </div>
  );
}

interface Props {
  content: string;
  sources: Source[];
  onSource: (source: Source) => void;
}

/** Renders an answer. Raw HTML is never interpreted and images are never loaded, because an address
 * written by a hijacked model could carry private text to somebody else's server. */
export const Markdown = memo(function Markdown({ content, sources, onSource }: Props) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight, rehypeCitations]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer nofollow" title={href}>
              {children}
            </a>
          ),
          img: ({ alt }) => <span className="muted">[image{alt ? `: ${alt}` : ""}]</span>,
          pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
          table: ({ children }) => (
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            <div className="table-scroll" tabIndex={0} role="region" aria-label="Table">
              <table>{children}</table>
            </div>
          ),
          cite: ({ node }) => {
            const number = Number(node?.properties.dataSource);
            const source = sources.find((item) => item.number === number);
            if (!source) return null;
            return (
              <button
                type="button"
                className="citation"
                onClick={() => onSource(source)}
                aria-label={`Source ${number}: ${source.title}`}
                title={source.title}
              >
                {number}
              </button>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
