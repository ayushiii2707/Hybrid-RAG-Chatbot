import { vi } from "vitest";
import type { ChatEvent } from "./api/types";

type Handler = (
  body: unknown,
  request: { url: URL; init: RequestInit },
) => Response | Promise<Response>;

export const json = (body: unknown, status = 200) => Response.json(body, { status });
export const problem = (status: number, code: string, message: string) =>
  json({ error: { code, message } }, status);

/** A response whose events the test sends one at a time. */
export function liveStream() {
  let controller: ReadableStreamDefaultController<Uint8Array> | undefined;
  const body = new ReadableStream<Uint8Array>({
    start(created) {
      controller = created;
    },
  });
  return {
    response: new Response(body),
    send: (event: ChatEvent) =>
      controller?.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`)),
    end: () => controller?.close(),
  };
}

/** Replaces fetch with handlers such as { "POST /chat": () => json({}) }. */
export function serve(handlers: Record<string, Handler>) {
  const calls: { route: string; body: unknown; token: string | null }[] = [];
  vi.stubGlobal("fetch", (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost");
    const route = `${init.method ?? "GET"} ${url.pathname.replace("/api", "")}`;
    const body: unknown = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
    calls.push({ route, body, token: new Headers(init.headers).get("Authorization") });
    const handler = handlers[route];
    if (!handler) throw new Error(`No handler for ${route}`);
    return Promise.resolve(handler(body, { url, init }));
  });
  return calls;
}

export const USER = {
  id: "u1",
  email: "mira@example.com",
  display_name: "Mira",
  role: "user" as const,
  email_verified: true,
};
export const SESSION = { access_token: "token-1", expires_in: 900, user: USER };
