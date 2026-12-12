import { FileText, LogOut, Pencil, Settings, SquarePen, Trash2, Users } from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";
import type { Conversation, User } from "../api/types";
import { ConfirmButton } from "../ui/ConfirmButton";
import { OrbitMark } from "../ui/Orbit";
import { ThemeToggle } from "../ui/theme";

interface Props {
  user: User;
  conversations: Conversation[];
  currentId: string | null;
  search: string;
  onSearch: (text: string) => void;
  onOpen: (id: string | null) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onPanel: (panel: "documents" | "account" | "admin") => void;
  onSignOut: () => void;
}

function Row({
  item,
  current,
  onOpen,
  onRename,
  onDelete,
}: { item: Conversation; current: boolean } & Pick<Props, "onOpen" | "onRename" | "onDelete">) {
  const [editing, setEditing] = useState(false);
  if (editing) {
    const save = (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const title = String(new FormData(event.currentTarget).get("title")).trim();
      if (title) onRename(item.id, title);
      setEditing(false);
    };
    return (
      <li>
        <form onSubmit={save}>
          <input
            name="title"
            aria-label="Conversation name"
            defaultValue={item.title}
            maxLength={200}
            ref={(element) => element?.focus()}
            onBlur={(event) => event.currentTarget.form?.requestSubmit()}
            onKeyDown={(event) => event.key === "Escape" && setEditing(false)}
          />
        </form>
      </li>
    );
  }
  return (
    <li className="conversation" data-current={current}>
      <button
        type="button"
        className="conversation-title truncate"
        aria-current={current ? "page" : undefined}
        onClick={() => onOpen(item.id)}
      >
        {item.title}
      </button>
      <span className="conversation-actions">
        <button
          type="button"
          className="icon-button icon-button-small"
          aria-label={`Rename ${item.title}`}
          title="Rename"
          onClick={() => setEditing(true)}
        >
          <Pencil aria-hidden />
        </button>
        <ConfirmButton
          label={`Delete ${item.title}`}
          confirm="Delete"
          className="icon-button icon-button-small"
          onConfirm={() => onDelete(item.id)}
        >
          <Trash2 aria-hidden />
        </ConfirmButton>
      </span>
    </li>
  );
}

export function Sidebar(props: Props) {
  const { user, conversations, currentId, search, onSearch, onOpen, onPanel, onSignOut } = props;
  return (
    <>
      <header className="sidebar-brand">
        <OrbitMark /> Relatus
      </header>
      <button type="button" className="button new-chat" onClick={() => onOpen(null)}>
        <SquarePen aria-hidden /> New chat
      </button>
      <search>
        <input
          type="search"
          placeholder="Search conversations"
          aria-label="Search conversations"
          value={search}
          onChange={(event) => onSearch(event.target.value)}
        />
      </search>
      <nav className="conversations" aria-label="Conversations">
        <ul>
          {conversations.map((item) => (
            <Row
              key={item.id}
              item={item}
              current={item.id === currentId}
              onOpen={onOpen}
              onRename={props.onRename}
              onDelete={props.onDelete}
            />
          ))}
        </ul>
        {conversations.length === 0 && (
          <p className="muted small">
            {search ? "No conversation matches." : "Your conversations will appear here."}
          </p>
        )}
      </nav>
      <div className="sidebar-footer">
        <button type="button" className="sidebar-link" onClick={() => onPanel("documents")}>
          <FileText aria-hidden /> Documents
        </button>
        {user.role === "admin" && (
          <button type="button" className="sidebar-link" onClick={() => onPanel("admin")}>
            <Users aria-hidden /> Administration
          </button>
        )}
        <button type="button" className="sidebar-link" onClick={() => onPanel("account")}>
          <Settings aria-hidden /> <span className="truncate">{user.display_name}</span>
        </button>
        <div className="sidebar-row">
          <button type="button" className="sidebar-link" onClick={onSignOut}>
            <LogOut aria-hidden /> Sign out
          </button>
          <ThemeToggle />
        </div>
      </div>
    </>
  );
}
