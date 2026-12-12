import { useCallback, useEffect, useReducer, useRef } from "react";
import { api, streamAnswer } from "../api/client";
import type { ConversationDetail, Message, Mode, Source } from "../api/types";
import { errorText } from "../ui/errorText";

export type Phase = "idle" | "loading" | "thinking" | "searching" | "writing" | "stopping";

interface State {
  conversationId: string | null;
  messages: Message[];
  phase: Phase;
  error: string;
}

type Action =
  | { type: "reset"; id: string | null; phase: Phase }
  | { type: "loaded"; conversation: ConversationDetail }
  | { type: "asked"; message: Message | null }
  | { type: "started"; id: string }
  | { type: "phase"; phase: Phase }
  | { type: "sources"; sources: Source[] }
  | { type: "delta"; text: string }
  | { type: "answered"; message: Message }
  | { type: "failed"; error: string; withdraw?: boolean }
  | { type: "feedback"; id: string; feedback: 1 | -1 | null };

const draft = (): Message => ({
  id: "draft",
  role: "assistant",
  content: "",
  status: "streaming",
  citations: [],
});

const editDraft = (messages: Message[], change: (message: Message) => Message) =>
  messages.map((message) => (message.id === "draft" ? change(message) : message));

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "reset":
      return { conversationId: action.id, messages: [], phase: action.phase, error: "" };
    case "loaded":
      return {
        conversationId: action.conversation.id,
        messages: action.conversation.messages,
        phase: "idle",
        error: "",
      };
    case "asked": {
      // Without a new question this is a regeneration, which replaces the last answer.
      const last = state.messages.at(-1);
      const kept =
        !action.message && last?.role === "assistant"
          ? state.messages.slice(0, -1)
          : state.messages;
      return {
        ...state,
        messages: [...kept, ...(action.message ? [action.message] : []), draft()],
        phase: "thinking",
        error: "",
      };
    }
    case "started":
      return { ...state, conversationId: action.id };
    case "phase":
      return { ...state, phase: action.phase };
    case "sources":
      return {
        ...state,
        messages: editDraft(state.messages, (m) => ({ ...m, citations: action.sources })),
      };
    case "delta":
      return {
        ...state,
        phase: "writing",
        messages: editDraft(state.messages, (m) => ({ ...m, content: m.content + action.text })),
      };
    case "answered":
      return {
        ...state,
        phase: "idle",
        messages: editDraft(state.messages, () => action.message),
      };
    case "failed": {
      const messages = state.messages.filter((m) => m.id !== "draft");
      return {
        ...state,
        phase: "idle",
        error: action.error,
        messages: action.withdraw ? messages.slice(0, -1) : messages,
      };
    }
    case "feedback":
      return {
        ...state,
        messages: state.messages.map((m) =>
          m.id === action.id ? { ...m, feedback: action.feedback } : m,
        ),
      };
  }
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** One conversation: loading it, asking, streaming the answer, stopping and regenerating. */
export function useChat(openId: string | null, onChanged: (id: string) => void) {
  const [state, dispatch] = useReducer(reducer, {
    conversationId: openId,
    messages: [],
    phase: openId ? "loading" : "idle",
    error: "",
  });
  const stream = useRef<AbortController | null>(null);
  // The conversation on screen, readable from callbacks that outlive a render.
  const shown = useRef<string | null>(null);

  useEffect(() => {
    if (openId === shown.current && openId !== null) return; // created here a moment ago
    stream.current?.abort();
    stream.current = null;
    shown.current = openId;
    dispatch({ type: "reset", id: openId, phase: openId ? "loading" : "idle" });
    if (!openId) return;
    let current = true;
    api<ConversationDetail>(`/conversations/${openId}`)
      .then((conversation) => current && dispatch({ type: "loaded", conversation }))
      .catch((error: unknown) => current && dispatch({ type: "failed", error: errorText(error) }));
    return () => {
      current = false;
      // Lets the same conversation load again, for example when React re-runs effects in development.
      if (!stream.current) shown.current = null;
    };
  }, [openId]);

  useEffect(() => () => stream.current?.abort(), []);

  /** After a stop, shows what the server saved, which may be a few words more than arrived here. */
  const syncStopped = useCallback(async (id: string, active: () => boolean) => {
    dispatch({ type: "phase", phase: "stopping" });
    for (const wait of [250, 500, 1000, 2000, 4000]) {
      await pause(wait);
      if (!active()) return;
      try {
        const conversation = await api<ConversationDetail>(`/conversations/${id}`);
        if (!active()) return;
        if (conversation.messages.at(-1)?.role === "assistant") {
          dispatch({ type: "loaded", conversation });
          return;
        }
      } catch {
        // Tried again below.
      }
    }
    dispatch({ type: "failed", error: "The answer was stopped." });
  }, []);

  const run = useCallback(
    async (
      request: Parameters<typeof streamAnswer>[0],
      question: Message | null,
    ): Promise<boolean> => {
      if (stream.current) return false;
      const controller = new AbortController();
      stream.current = controller;
      const active = () => stream.current === controller;
      let id = "regenerate" in request ? request.regenerate : request.conversation_id;
      let accepted = false;
      let problem = "";
      let finished = false;
      dispatch({ type: "asked", message: question });
      try {
        for await (const event of streamAnswer(request, controller.signal)) {
          if (!active()) return true;
          if (event.type === "start") {
            accepted = true;
            id = event.conversation_id;
            shown.current = id;
            dispatch({ type: "started", id });
            onChanged(id);
          } else if (event.type === "status") dispatch({ type: "phase", phase: "searching" });
          else if (event.type === "sources") {
            dispatch({ type: "phase", phase: "thinking" });
            dispatch({ type: "sources", sources: event.sources });
          } else if (event.type === "delta") dispatch({ type: "delta", text: event.text });
          else if (event.type === "error") problem = event.message;
          else {
            finished = true;
            dispatch({ type: "answered", message: event.message });
          }
        }
        if (!finished && !controller.signal.aborted) {
          problem = "The connection was lost before the answer was finished.";
        }
      } catch (error) {
        if (!controller.signal.aborted) problem = errorText(error);
      }
      if (!active()) return true;
      if (id && !finished && accepted) await syncStopped(id, active);
      if (!active()) return true;
      stream.current = null;
      // A question the server never accepted goes back into the input box.
      if (problem || !accepted) {
        dispatch({ type: "failed", error: problem, withdraw: !accepted && !!question });
      }
      if (id && accepted) onChanged(id);
      return accepted || !question;
    },
    [onChanged, syncStopped],
  );

  const ask = useCallback(
    (content: string, mode: Mode) =>
      run(
        { content, mode, ...(shown.current ? { conversation_id: shown.current } : {}) },
        { id: crypto.randomUUID(), role: "user", content, status: "complete", citations: [] },
      ),
    [run],
  );

  const regenerate = useCallback(
    (mode: Mode) => {
      if (shown.current) void run({ regenerate: shown.current, mode }, null);
    },
    [run],
  );

  const stop = useCallback(() => {
    dispatch({ type: "phase", phase: "stopping" });
    stream.current?.abort();
  }, []);

  const rate = useCallback(async (id: string, feedback: 1 | -1 | null) => {
    dispatch({ type: "feedback", id, feedback });
    await api(`/messages/${id}/feedback`, { method: "PUT", body: { feedback } }).catch(() =>
      dispatch({ type: "feedback", id, feedback: null }),
    );
  }, []);

  return {
    ...state,
    busy: !["idle", "loading"].includes(state.phase),
    ask,
    regenerate,
    stop,
    rate,
  };
}
