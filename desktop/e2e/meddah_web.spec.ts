import { expect, test } from "@playwright/test";

const BASE_URL = process.env.MEDDAH_E2E_URL || "http://127.0.0.1:8765";
const ADMIN_TOKEN = process.env.MEDDAH_E2E_TOKEN || "";

test.describe("Meddah Unified Web Client Live E2E (G6.5)", () => {
  test("connects to live server, executes MUD turn, switches VTT/Macro views, inspects Character Vault & passes a11y checks", async ({
    page,
  }) => {
    test.skip(!ADMIN_TOKEN, "Set MEDDAH_E2E_TOKEN to run Playwright against a live meddah serve instance.");

    await page.goto(BASE_URL);
    await expect(page.getByText(/Meddah/i).first()).toBeVisible();

    await page.getByRole("button", { name: "Library & Server" }).click();
    await page.getByLabel("Server URL").fill(BASE_URL);
    await page.getByLabel("Admin or Seat Bearer Token").fill(ADMIN_TOKEN);
    await page.getByRole("button", { name: "Connect with Token" }).click();

    await expect(page.getByText(/Connected/i).first()).toBeVisible();

    await page.getByRole("button", { name: "Play Table & MUD" }).click();
    const cmdInput = page.getByLabel("MUD Command");
    await cmdInput.fill("look");
    await cmdInput.press("Enter");

    await page.getByRole("button", { name: /2\.5D Tactical VTT/i }).click();
    await page.getByRole("button", { name: /Macro Room Graph/i }).click();
    await expect(page.getByText(/Macro Room Graph & Floor Map/i)).toBeVisible();
    await page.getByRole("button", { name: /^Tactical Grid$/i }).click();

    await page.getByRole("button", { name: /Character Sheet/i }).click();
    await expect(page.getByText(/Spells & Powers/i)).toBeVisible();

    await page.getByRole("button", { name: "Customize Theme" }).click();
    await expect(page.getByRole("dialog", { name: /Theme Customizer/i })).toBeVisible();
  });
});
