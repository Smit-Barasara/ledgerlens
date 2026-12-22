import { expect, test } from "@playwright/test";

test("login and registration routes render", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in to LedgerLens" })).toBeVisible();

  await page.getByRole("link", { name: "Register organisation" }).click();
  await expect(page).toHaveURL(/\/register$/);
  await expect(page.getByRole("heading", { name: "Register your organisation" })).toBeVisible();

  await page.goto("/reset/request");
  await expect(page.getByRole("heading", { name: "Reset password" })).toBeVisible();
});
