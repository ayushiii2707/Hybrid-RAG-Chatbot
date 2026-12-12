import { readEvents } from "./sse";
import type { ChatEvent, Mode, Session } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

// The access token lives only in memory, out of reach of anything that can read browser storage.
// Reloading the page gets a new one through the httpOnly refresh cookie.
let accessToken: string | null = null;
let onSignedOut: () => void = () => undefined;
let refreshing: Promise<Session | null> | null = null;

export function setSession(session: Session | null): void {
  accessToken = session?.access_token ?? null;
}

export function whenSignedOut(callback: () => void): void {
  onSignedOut = callback;
}

async function toError(response: Response): Promise<ApiError> {
  const fallback =
    response.status >= 500
      ? "The server is not available right now. Please try again."
      : "That did not work. Please try again.";
  try {
    const body = (await response.json()) as { error?: { code?: string; message?: string } };
    return new ApiError(
      response.status,
      body.error?.code ?? "error",
      body.error?.message ?? fallback,
    );
  } catch {
    return new ApiError(response.status, "error", fallback);
  }
}

async function send(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  try {
    return await fetch(`/api${path}`, { ...init, headers });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(
      0,
      "offline",
      "You seem to be offline. Check your connection and try again.",
    );
  }
}

/** Gets a new access token. Each refresh token works once, so tabs must take turns. */
export function refreshSession(): Promise<Session | null> {
  const run = async () => {
    const response = await send("/auth/refresh", { method: "POST" });
    if (response.status === 401) return null;
    if (!response.ok) throw await toError(response);
    return (await response.json()) as Session;
  };
  refreshing ??= (
    "locks" in navigator
      ? navigator.locks.request("refresh-session", run).then((session) => session)
      : run()
  )
    .then((session) => {
      setSession(session);
      return session;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

async function authorised(path: string, init: RequestInit): Promise<Response> {
  let response = await send(path, init);
  if (response.status === 401 && accessToken) {
    if (await refreshSession()) response = await send(path, init);
    else onSignedOut();
  }
  if (!response.ok) throw await toError(response);
  return response;
}

export async function api<T = void>(
  path: string,
  { method = "GET", body }: { method?: string; body?: unknown } = {},
): Promise<T> {
  const isForm = body instanceof FormData;
  const response = await authorised(path, {
    method,
    headers: body === undefined || isForm ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? null : isForm ? body : JSON.stringify(body),
  });
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export async function* streamAnswer(
  request:
    { content: string; conversation_id?: string; mode: Mode } | { regenerate: string; mode: Mode },
  signal: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const again = "regenerate" in request;
  const response = await authorised(
    again ? `/conversations/${request.regenerate}/regenerate` : "/chat",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(again ? { mode: request.mode } : request),
      signal,
    },
  );
  if (response.body) yield* readEvents(response.body);
}
