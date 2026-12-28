import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

// Actual application and browser, not a fabricated backend. The unavailable
// backend/external network forces the already-labeled demo/offline workflow;
// do not use these observations to certify live records or geometry.
const base = new URL(process.env.GUI_BASE_URL || "http://127.0.0.1:5173");
const out = path.resolve(process.env.GUI_ARTIFACT_DIR || "artifacts/gui-runtime-matrix");
fs.mkdirSync(out, { recursive: true });
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const browser = await chromium.launch(executablePath ? { executablePath, args: ["--no-sandbox"] } : {});
const measurements = [];
try {
  for (const width of [390, 1440]) {
    for (const scenario of ["normal", "absent", "throw", "denied-write"]) {
      const page = await browser.newPage({ viewport: { width, height: 900 } });
      const errors = [];
      const mutations = [];
      page.on("pageerror", (error) => errors.push(error.name));
      await page.route("**/*", async (route) => {
        if (!["GET", "OPTIONS"].includes(route.request().method())) {
          mutations.push(route.request().method());
          return route.abort();
        }
        return new URL(route.request().url()).origin === base.origin ? route.continue() : route.abort();
      });
      await page.addInitScript((mode) => {
        if (mode === "absent") Object.defineProperty(window, "localStorage", { configurable: true, value: undefined });
        if (mode === "throw") Object.defineProperty(window, "localStorage", {
          configurable: true,
          get() { throw new DOMException("Storage unavailable", "SecurityError"); },
        });
        if (mode === "denied-write") {
          const original = Storage.prototype.setItem;
          Object.defineProperty(Storage.prototype, "setItem", {
            configurable: true,
            value(key, value) {
              if (this === window.localStorage) throw new DOMException("Storage denied", "QuotaExceededError");
              return original.call(this, key, value);
            },
          });
        }
      }, scenario);
      await page.goto(new URL("/#mod=command", base).href, { waitUntil: "domcontentloaded" });
      await page.getByRole("heading", { name: "Command Center", exact: true }).waitFor({ timeout: 30000 });
      await page.getByText(/UNCLASSIFIED · DEMO · NOT FOR DISTRIBUTION/).waitFor({ timeout: 30000 });
      await page.evaluate(() => document.fonts.ready);
      const layout = await page.evaluate(() => {
        const content = document.querySelector(".command-content");
        const cards = document.querySelector(".command-content > .cards");
        const timeline = document.querySelector(".command-activity-grid");
        const details = document.querySelector(".command-detail-grid");
        if (!content || !cards || !timeline || !details) return null;
        const a = cards.getBoundingClientRect(), t = timeline.getBoundingClientRect(), d = details.getBoundingClientRect();
        return {
          nonOverlapping: a.bottom <= t.top + 1 && t.bottom <= d.top + 1,
          localWidth: content.scrollWidth <= content.clientWidth + 1,
          scrollable: content.scrollHeight > content.clientHeight,
          globalWidth: document.documentElement.scrollWidth <= innerWidth + 1,
        };
      });
      assert.deepEqual(layout, { nonOverlapping: true, localWidth: true, scrollable: true, globalWidth: true });
      await page.screenshot({ path: path.join(out, `shell-${scenario}-${width}.png`) });
      const theme = await page.locator("html").getAttribute("data-theme");
      const next = theme === "dark" ? "light" : "dark";
      await page.getByRole("button", { name: `Switch to ${next} theme` }).click({ timeout: 5000 });
      await page.waitForFunction((wanted) => document.documentElement.dataset.theme === wanted, next);
      const selected = page.getByRole("button", { name: "BLOCKED", exact: true });
      await selected.click({ timeout: 5000 });
      await page.waitForFunction(() => [...document.querySelectorAll("button")].some((b) => b.textContent.trim() === "BLOCKED" && b.getAttribute("aria-pressed") === "true"));
      assert.equal(await page.getByRole("button", { name: "ALL", exact: true }).getAttribute("aria-pressed"), "false");
      await page.screenshot({ path: path.join(out, `shell-${scenario}-${width}-activity.png`) });
      assert.deepEqual(errors, []);
      assert.deepEqual(mutations, []);
      measurements.push({ width, scenario, boot: "PASS", theme: "PASS", filter: "PASS", layout, pageErrors: 0, networkMutations: 0 });
      await page.close();
    }
  }
  console.log("shell storage runtime: 8/8 scenarios; healthy, absent, throwing and write-denied storage at 390/1440; command layout, theme and activity filter PASS");
} finally {
  await browser.close();
  fs.writeFileSync(path.join(out, "shell-storage-runtime.json"), JSON.stringify(measurements, null, 2) + "\n");
}
