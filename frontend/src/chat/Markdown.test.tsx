import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { Markdown } from "./Markdown";

const source = {
  number: 1,
  document_id: "d1",
  title: "policy.md",
  page: 2,
  section: "",
  excerpt: "28 days",
  score: 0.9,
};

const show = (content: string, onSource = vi.fn()) => ({
  onSource,
  ...render(<Markdown content={content} sources={[source]} onSource={onSource} />),
});

it("opens the source behind a citation", async () => {
  const { onSource } = show("You get 28 days [1].");
  await userEvent.click(screen.getByRole("button", { name: "Source 1: policy.md" }));
  expect(onSource).toHaveBeenCalledWith(source);
});

it("accepts the model's own notation while streaming and hides unknown sources", () => {
  const { container } = show("One [S1], two [S1, 9], three [7].");
  expect(screen.getAllByRole("button")).toHaveLength(2);
  expect(container).toHaveTextContent("One 1, two 1, three .");
});

it("leaves code alone", () => {
  const { container } = show("`items[1]`\n\n```js\nlist[1]\n```");
  expect(container.querySelectorAll(".citation")).toHaveLength(0);
  expect(container).toHaveTextContent("list[1]");
});

it("never loads images or runs HTML from an answer", () => {
  const { container } = show(
    '![x](https://evil.example/?d=private)\n\n<img src="https://evil.example" onerror="alert(1)">\n\n[go](javascript:alert(1))',
  );
  expect(container.querySelector("img, script")).toBeNull();
  expect(container.innerHTML).not.toContain("javascript:");
});

it("opens links safely", () => {
  show("[docs](https://example.com)");
  expect(screen.getByRole("link")).toHaveAttribute("rel", expect.stringContaining("noopener"));
});
