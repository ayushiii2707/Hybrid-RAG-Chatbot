import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const PHRASE = "quiet river stone";
const POLICY =
  "# Leave\n\nEmployees receive 28 vacation days each year. Unused days expire in March.";

async function register(page: Page): Promise<string> {
  const email = `e2e-${crypto.randomUUID()}@example.com`;
  await page.goto("/");
  await page.getByRole("button", { name: /get started/i }).click();
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Name").fill("Robin");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PHRASE);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: /would you like to know/i })).toBeVisible();
  return email;
}

async function openMenu(page: Page) {
  const menu = page.getByRole("button", { name: "Open menu" });
  if (await menu.isVisible()) await menu.click();
}

/** Waits for movement to end, because half-faded text fails contrast checks. */
async function checkAccessibility(page: Page) {
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => undefined)),
    ),
  );
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" | ")}`)).toEqual([]);
}

async function noSidewaysScroll(page: Page) {
  const extra = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(extra).toBe(0);
}

for (const scheme of ["light", "dark"] as const) {
  test(`is accessible in ${scheme} mode`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
    await expect(page.getByRole("button", { name: /get started/i })).toBeVisible();
    await checkAccessibility(page);
    await noSidewaysScroll(page);
    await page.getByRole("button", { name: /get started/i }).click();
    await checkAccessibility(page);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toBeHidden();

    await register(page);
    await checkAccessibility(page);
    await noSidewaysScroll(page);
    await page.getByRole("button", { name: "Add documents" }).click();
    await expect(page.getByText("No files yet.")).toBeVisible();
    await checkAccessibility(page);
  });
}

test("answers from an uploaded document and shows the passage", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
  await register(page);

  await page.getByRole("button", { name: "Add documents" }).click();
  await page
    .getByTestId("file-input")
    .setInputFiles({ name: "policy.md", mimeType: "text/markdown", buffer: Buffer.from(POLICY) });
  await expect(page.getByText(/^Ready/)).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press("Escape");

  await page
    .getByRole("textbox", { name: "Message" })
    .fill("How many vacation days do employees receive each year?");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Source 1: policy.md" }).click();
  await expect(page.getByRole("complementary", { name: "Source 1" })).toContainText("28 vacation");
  await checkAccessibility(page);
  await page.keyboard.press("Escape");

  // The session and the conversation survive a reload; the access token is not in storage.
  await expect(page).toHaveURL(/\/c\//);
  await page.reload();
  await expect(page.getByRole("button", { name: "Source 1: policy.md" })).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage }))).not.toContain("eyJ");

  // A refused refresh before signing in is normal and is logged by the browser itself.
  expect(errors.filter((text) => !text.includes("401"))).toEqual([]);
});

test("renames, finds and deletes a conversation", async ({ page }) => {
  await register(page);
  await page.getByRole("textbox", { name: "Message" }).fill("Tell me about tides");
  await page.keyboard.press("Enter");
  await expect(page.getByText("General answer.")).toBeVisible();
  await openMenu(page);
  const list = page.getByRole("navigation", { name: "Conversations" });
  await list.getByRole("button", { name: "Rename Tell me about tides" }).click();
  await page.getByLabel("Conversation name").fill("Sea levels");
  await page.keyboard.press("Enter");
  await expect(list.getByRole("button", { name: "Sea levels", exact: true })).toBeVisible();
  await page.getByLabel("Search conversations").fill("nothing like it");
  await expect(page.getByText("No conversation matches.")).toBeVisible();
  await page.getByLabel("Search conversations").fill("sea");
  await list.getByRole("button", { name: "Delete Sea levels" }).click();
  await list.getByRole("button", { name: "Delete: Delete Sea levels" }).click();
  await expect(list.getByRole("button", { name: "Sea levels", exact: true })).toBeHidden();
});

test("two tabs stay signed in when both reload at once", async ({ page, context }) => {
  await register(page);
  const other = await context.newPage();
  await other.goto("/");
  await Promise.all([page.reload(), other.reload()]);
  for (const tab of [page, other]) {
    await expect(tab.getByRole("heading", { name: /would you like to know/i })).toBeVisible();
  }
});

test("signs out and cannot go back in", async ({ page }) => {
  await register(page);
  await openMenu(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: /get started/i })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: /get started/i })).toBeVisible();
});
