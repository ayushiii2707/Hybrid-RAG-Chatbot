import { beforeEach, describe, expect, it, vi } from "vitest";
import { json, problem, serve, SESSION } from "../test-server";
import { api, refreshSession, setSession, whenSignedOut } from "./client";
import { readEvents } from "./sse";
import type { ChatEvent } from "./types";

beforeEach(() => setSession(SESSION));

describe("api", () => {
  it("renews an expired token once and repeats the request", async () => {
    let expired = true;
    const calls = serve({
      "GET /documents": () => (expired ? problem(401, "invalid_token", "Expired") : json([])),
      "POST /auth/refresh": () => {
        expired = false;
        return json({ ...SESSION, access_token: "token-2" });
      },
    });
    expect(await Promise.all([api("/documents"), api("/documents")])).toEqual([[], []]);
    expect(calls.filter((c) => c.route === "POST /auth/refresh")).toHaveLength(1);
    expect(calls.at(-1)?.token).toBe("Bearer token-2");
  });

  it("reports a signed-out session", async () => {
    const signedOut = vi.fn();
    whenSignedOut(signedOut);
    serve({
      "GET /documents": () => problem(401, "invalid_token", "Expired"),
      "POST /auth/refresh": () => problem(401, "invalid_token", "Please sign in again."),
    });
    await expect(api("/documents")).rejects.toThrow("Expired");
    expect(signedOut).toHaveBeenCalledOnce();
  });

  it("never puts the token in browser storage", async () => {
    serve({ "POST /auth/refresh": () => json(SESSION) });
    await refreshSession();
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("token-1");
  });

  it("explains a failed connection and a broken server", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
    await expect(api("/documents")).rejects.toThrow("offline");
    serve({ "GET /documents": () => new Response("<html>", { status: 502 }) });
    await expect(api("/documents")).rejects.toThrow("server is not available");
  });
});

it("joins streamed events split anywhere, even inside a character", async () => {
  const bytes = new TextEncoder().encode(
    'data: {"type":"delta","text":"Grüße 👋"}\n\ndata: {"type":"delta","text":"!"}\n\n',
  );
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  });
  const events: ChatEvent[] = [];
  for await (const event of readEvents(body)) events.push(event);
  expect(events).toEqual([
    { type: "delta", text: "Grüße 👋" },
    { type: "delta", text: "!" },
  ]);
});
