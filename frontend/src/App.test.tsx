import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { setSession } from "./api/client";
import type { ChatEvent, Message } from "./api/types";
import { App } from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { json, liveStream, problem, serve, SESSION, USER } from "./test-server";

vi.mock("./landing/ThreeScene", () => ({ default: () => null }));

const ID = "11111111-1111-4111-8111-111111111111";
const PHRASE = "quiet river stone";
const signedOut = () => problem(401, "not_signed_in", "Please sign in.");
const start: ChatEvent = { type: "start", conversation_id: ID, user_message_id: "m1" };
const answer = (content: string, extra: Partial<Message> = {}): Message => ({
  id: "m2",
  role: "assistant",
  content,
  status: "complete",
  citations: [],
  feedback: null,
  ...extra,
});
const saved = (messages: object[]) => () =>
  json({ id: ID, title: "Saved", updated_at: "", messages });
const base = {
  "POST /auth/refresh": () => json(SESSION),
  "GET /conversations": () => json([]),
};

function open() {
  setSession(null);
  render(
    <AuthProvider>
      <App />
    </AuthProvider>,
  );
  return userEvent.setup();
}

async function openSignIn() {
  const user = open();
  await user.click(await screen.findByRole("button", { name: /get started/i }));
  return user;
}

it("registers, confirms the email and arrives in the chat", async () => {
  const calls = serve({
    ...base,
    "POST /auth/refresh": signedOut,
    "POST /auth/register": () => json({ verification_required: true, session: null }, 201),
    "POST /auth/verify-email": () => json(SESSION),
  });
  const user = await openSignIn();
  await user.click(screen.getByRole("button", { name: "Create an account" }));
  await user.type(screen.getByLabelText("Name"), "Mira");
  await user.type(screen.getByLabelText("Email"), USER.email);
  await user.type(screen.getByLabelText("Password"), PHRASE);
  await user.click(screen.getByRole("button", { name: "Create account" }));
  await user.type(await screen.findByLabelText("6-digit code"), "123456");
  await user.click(screen.getByRole("button", { name: "Confirm" }));
  await screen.findByRole("heading", { name: "What would you like to know?" }, { timeout: 5000 });
  expect(calls.find((c) => c.route === "POST /auth/verify-email")?.body).toEqual({
    email: USER.email,
    code: "123456",
  });
});

it("resets a forgotten password with an emailed code", async () => {
  const calls = serve({
    "POST /auth/refresh": signedOut,
    "POST /auth/forgot-password": () => json({ message: "A code is on its way." }, 202),
    "POST /auth/reset-password": () => json({ message: "Your password was changed." }),
  });
  const user = await openSignIn();
  await user.click(screen.getByRole("button", { name: "Forgot password?" }));
  await user.type(screen.getByLabelText("Email"), USER.email);
  await user.click(screen.getByRole("button", { name: "Send code" }));
  expect(await screen.findByText("A code is on its way.")).toBeVisible();
  await user.type(screen.getByLabelText("6-digit code"), "654321");
  await user.type(screen.getByLabelText("New password"), PHRASE);
  await user.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByText("Your password was changed.")).toBeVisible();
  expect(calls.at(-1)?.body).toEqual({ email: USER.email, code: "654321", password: PHRASE });
});

it("shows a wrong password as an error", async () => {
  serve({
    "POST /auth/refresh": signedOut,
    "POST /auth/login": () => problem(401, "invalid_login", "Email or password is incorrect."),
  });
  const user = await openSignIn();
  await user.type(screen.getByLabelText("Email"), USER.email);
  await user.type(screen.getByLabelText("Password"), "nope");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
});

it("streams an answer word by word and shows its source", async () => {
  const stream = liveStream();
  const source = {
    number: 1,
    document_id: "d1",
    title: "policy.md",
    page: 2,
    section: "Leave",
    excerpt: "Employees receive 28 days.",
    score: 0.9,
  };
  const calls = serve({ ...base, "POST /chat": () => stream.response });
  const user = open();
  await user.type(await screen.findByLabelText("Message"), "How many days?{Enter}");
  stream.send(start);
  stream.send({ type: "status", stage: "searching" });
  expect(await screen.findByText("Searching your documents…")).toBeVisible();
  stream.send({ type: "sources", route: "documents", sources: [source] });
  stream.send({ type: "delta", text: "You get " });
  expect(await screen.findByText("You get")).toBeVisible();
  stream.send({ type: "delta", text: "28 days [S1]." });
  stream.send({ type: "done", message: answer("You get 28 days [1].", { citations: [source] }) });
  stream.end();
  await screen.findByRole("button", { name: "Copy answer" });
  await user.click(screen.getByRole("button", { name: "Source 1: policy.md" }));
  const panel = screen.getByRole("complementary", { name: "Source 1" });
  expect(panel).toHaveTextContent("Employees receive 28 days.");
  expect(location.pathname).toBe(`/c/${ID}`);
  expect(calls.filter((c) => c.route === `GET /conversations/${ID}`)).toHaveLength(0);
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("complementary")).toBeNull();
});

it("stops an answer and keeps what was written", async () => {
  const stream = liveStream();
  serve({
    ...base,
    "POST /chat": (_, { init }) => {
      init.signal?.addEventListener("abort", () => stream.end());
      return stream.response;
    },
    [`GET /conversations/${ID}`]: saved([
      { id: "m1", role: "user", content: "Count", status: "complete", citations: [] },
      answer("one two", { status: "stopped" }),
    ]),
  });
  const user = open();
  await user.type(await screen.findByLabelText("Message"), "Count{Enter}");
  stream.send(start);
  stream.send({ type: "delta", text: "one" });
  await screen.findByText("one");
  await user.click(screen.getByRole("button", { name: "Stop answering" }));
  expect(await screen.findByText("You stopped this answer.")).toBeVisible();
  expect(screen.getByText("one two")).toBeVisible();
  expect(screen.getByRole("button", { name: "Send message" })).toBeInTheDocument();
});

it("recovers when stopped before the server has answered at all", async () => {
  serve({
    ...base,
    "POST /chat": (_, { init }) =>
      new Promise<Response>((_resolve, reject) => {
        init.signal?.addEventListener("abort", () =>
          reject(new DOMException("Stopped", "AbortError")),
        );
      }),
  });
  const user = open();
  const box = await screen.findByLabelText("Message");
  await user.type(box, "Never mind{Enter}");
  await user.click(await screen.findByRole("button", { name: "Stop answering" }));
  await screen.findByRole("button", { name: "Send message" });
  await waitFor(() => expect(box).toHaveValue("Never mind"));
});

it("gives the question back when the server does not take it", async () => {
  serve({ ...base, "POST /chat": () => problem(429, "rate_limited", "Too many requests.") });
  const user = open();
  const box = await screen.findByLabelText("Message");
  await user.type(box, "Hello there{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests.");
  await waitFor(() => expect(box).toHaveValue("Hello there"));
});

it("reports a connection lost in the middle of an answer", async () => {
  const stream = liveStream();
  serve({
    ...base,
    "POST /chat": () => stream.response,
    [`GET /conversations/${ID}`]: saved([answer("half", { status: "failed" })]),
  });
  const user = open();
  await user.type(await screen.findByLabelText("Message"), "Hello{Enter}");
  stream.send(start);
  stream.send({ type: "delta", text: "half" });
  await screen.findByText("half");
  stream.end();
  expect(await screen.findByRole("alert")).toHaveTextContent("connection was lost");
});

it("uploads a file and deletes it only after asking", async () => {
  let documents: object[] = [];
  const calls = serve({
    ...base,
    "GET /collections": () =>
      json([{ id: "c1", name: "My documents", is_shared: false, is_mine: true }]),
    "GET /documents": () => json(documents),
    "POST /documents": () => {
      documents = [
        {
          id: "d1",
          collection_id: "c1",
          filename: "plan.txt",
          size_bytes: 2048,
          status: "ready",
          error: null,
          page_count: 1,
        },
      ];
      return json(documents[0], 202);
    },
    "DELETE /documents/d1": () => {
      documents = [];
      return new Response(null, { status: 204 });
    },
  });
  const user = open();
  await user.click(await screen.findByRole("button", { name: "Documents" }));
  const dialog = within(screen.getByRole("dialog", { name: "Documents" }));
  await dialog.findByText("No files yet.");
  const huge = new File([], "huge.txt");
  Object.defineProperty(huge, "size", { value: 21 * 1024 * 1024 });
  await user.upload(dialog.getByTestId("file-input"), huge);
  expect(await dialog.findByText("huge.txt: Files can be at most 20 MB.")).toBeVisible();
  expect(calls.some((c) => c.route === "POST /documents")).toBe(false);
  await user.upload(dialog.getByTestId("file-input"), new File(["hello"], "plan.txt"));
  expect(await dialog.findByText("Ready · 2 KB")).toBeVisible();
  await user.click(dialog.getByRole("button", { name: "Delete plan.txt" }));
  expect(calls.some((c) => c.route.startsWith("DELETE"))).toBe(false);
  await user.click(dialog.getByRole("button", { name: "Delete: Delete plan.txt" }));
  expect(await dialog.findByText("No files yet.")).toBeVisible();
});

it("opens a conversation from its address", async () => {
  history.replaceState(null, "", `/c/${ID}`);
  serve({ ...base, [`GET /conversations/${ID}`]: saved([answer("From before")]) });
  open();
  expect(await screen.findByText("From before")).toBeVisible();
});
