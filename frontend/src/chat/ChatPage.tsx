import { ArrowDown, Calculator, FileText, Mail, Menu, X } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { AccountDialog } from "../account/AccountDialog";
import { api } from "../api/client";
import type { Mode, Source, User } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { DocumentsDialog } from "../documents/DocumentsDialog";
import { errorText } from "../ui/errorText";
import { OrbitMark } from "../ui/Orbit";
import { useMediaQuery } from "../ui/useMediaQuery";
import { Composer } from "./Composer";
import { MessageView } from "./MessageView";
import { Sidebar } from "./Sidebar";
import { SourcePanel } from "./SourcePanel";
import { useChat } from "./useChat";
import { useConversations } from "./useConversations";
import { useRoute } from "./useRoute";

const AdminDialog = lazy(() => import("../account/AdminDialog"));

const IDEAS = [
  { icon: Calculator, text: "Explain compound interest with an example" },
  { icon: FileText, text: "Summarise the documents I uploaded" },
  { icon: Mail, text: "Write a polite email asking for an update" },
];

export default function ChatPage({ user }: { user: User }) {
  const { signOut } = useAuth();
  const [openId, open] = useRoute();
  const { items, search, setSearch, reload } = useConversations();
  const [mode, setMode] = useState<Mode>("auto");
  const [panel, setPanel] = useState<"documents" | "account" | "admin" | null>(null);
  const [source, setSource] = useState<Source | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [problem, setProblem] = useState("");
  const narrow = useMediaQuery("(max-width: 800px)");

  const onChanged = useCallback(
    (id: string) => {
      open(id, true);
      void reload();
    },
    [open, reload],
  );
  const chat = useChat(openId, onChanged);
  const { messages, phase, busy } = chat;

  const scroller = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);
  useEffect(() => {
    if (following) scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [messages, following]);

  const change = async (work: Promise<unknown>) => {
    setProblem("");
    try {
      await work;
    } catch (error) {
      setProblem(errorText(error));
    }
    await reload();
  };

  const goTo = (id: string | null) => {
    open(id);
    setSource(null);
    setMenuOpen(false);
    setFollowing(true);
  };

  const ask = (text: string) => {
    setFollowing(true);
    return chat.ask(text, mode);
  };

  const last = messages.at(-1);
  // The list may be filtered or not loaded yet, so there is a fallback.
  const title = openId && (items.find((item) => item.id === openId)?.title ?? "Conversation");
  const menuHidden = narrow && !menuOpen;
  return (
    <div className="chat-layout">
      <a className="skip-link" href="#conversation">
        Skip to the conversation
      </a>
      {narrow && menuOpen && (
        <div className="backdrop" aria-hidden onClick={() => setMenuOpen(false)} />
      )}
      <div className="sidebar" data-open={menuOpen} inert={menuHidden}>
        <Sidebar
          user={user}
          conversations={items}
          currentId={openId}
          search={search}
          onSearch={setSearch}
          onOpen={goTo}
          onRename={(id, title) =>
            void change(api(`/conversations/${id}`, { method: "PATCH", body: { title } }))
          }
          onDelete={(id) => {
            if (id === openId) goTo(null);
            void change(api(`/conversations/${id}`, { method: "DELETE" }));
          }}
          onPanel={(next) => {
            setMenuOpen(false);
            setPanel(next);
          }}
          onSignOut={() => void signOut()}
        />
      </div>

      <main className="chat" id="conversation" tabIndex={-1}>
        {!narrow && title && <h1 className="sr-only">{title}</h1>}
        {narrow && (
          <header className="chat-header">
            <button
              type="button"
              className="icon-button"
              aria-label={menuOpen ? "Close menu" : "Open menu"}
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen(!menuOpen)}
            >
              {menuOpen ? <X aria-hidden /> : <Menu aria-hidden />}
            </button>
            {title ? (
              <h1 className="truncate">{title}</h1>
            ) : (
              <span className="truncate">New chat</span>
            )}
          </header>
        )}
        <div
          className="messages"
          ref={scroller}
          onScroll={({ currentTarget: box }) =>
            setFollowing(box.scrollHeight - box.scrollTop - box.clientHeight < 80)
          }
        >
          <div className="messages-inner">
            {messages.length === 0 && phase === "idle" && !openId && (
              <section className="welcome">
                <OrbitMark />
                <h1>What would you like to know?</h1>
                <p className="muted">
                  Ask about anything. Add documents and answers will show where they came from.
                </p>
                <ul>
                  {IDEAS.map(({ icon: Icon, text }) => (
                    <li key={text}>
                      <button type="button" className="idea" onClick={() => void ask(text)}>
                        <Icon aria-hidden />
                        {text}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {phase === "loading" && <p className="muted">Opening the conversation…</p>}
            {messages.map((message) => (
              <MessageView
                key={message.id}
                message={message}
                phase={message.status === "streaming" ? phase : null}
                canRegenerate={message === last && !busy}
                onRegenerate={() => chat.regenerate(mode)}
                onRate={(id, feedback) => void chat.rate(id, feedback)}
                onSource={setSource}
              />
            ))}
            <p role="alert" className="error" hidden={!(chat.error || problem)}>
              {chat.error || problem}
            </p>
            {chat.error && last?.role === "user" && (
              <button
                type="button"
                className="button button-small"
                onClick={() => chat.regenerate(mode)}
              >
                Try again
              </button>
            )}
          </div>
        </div>
        {/* Announces progress once, instead of reading out every word as it arrives. */}
        <p role="status" className="sr-only">
          {busy ? "Answering" : last?.role === "assistant" ? "Answer ready" : ""}
        </p>
        <div className="composer-area">
          {!following && (
            <button
              type="button"
              className="jump icon-button"
              aria-label="Jump to the latest message"
              onClick={() => setFollowing(true)}
            >
              <ArrowDown aria-hidden />
            </button>
          )}
          <Composer
            busy={busy}
            stopping={phase === "stopping"}
            mode={mode}
            onMode={setMode}
            onSend={ask}
            onStop={chat.stop}
            onAttach={() => setPanel("documents")}
          />
          <p className="muted small disclaimer">
            Relatus can make mistakes. Check important facts against the sources.
          </p>
        </div>
      </main>

      {source && <SourcePanel source={source} onClose={() => setSource(null)} />}
      {panel === "documents" && <DocumentsDialog user={user} onClose={() => setPanel(null)} />}
      {panel === "account" && <AccountDialog user={user} onClose={() => setPanel(null)} />}
      {panel === "admin" && (
        <Suspense>
          <AdminDialog user={user} onClose={() => setPanel(null)} />
        </Suspense>
      )}
    </div>
  );
}
