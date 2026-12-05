// Run from the pinned Web checkout with npm dependencies already installed.
// The probe uses only anonymous requests against the isolated TLS fixture.
import { chromium } from "@playwright/test";
import { writeFile } from "node:fs/promises";

const origin = process.env.NANA_UNIFIED_ORIGIN;
const spki = process.env.NANA_LOOPBACK_TLS_SPKI;
if (!/^https:\/\/127\.0\.0\.1:\d+$/.test(origin ?? "") || !/^[A-Za-z0-9+/]{43}=$/.test(spki ?? "")) {
  throw new Error("PINNED_LOOPBACK_TLS_REQUIRED");
}

async function probe(browser, { route, mobile, sample }) {
  const width = mobile ? 390 : 1440;
  const context = await browser.newContext({
    viewport: { width, height: 844 },
    isMobile: mobile,
    hasTouch: mobile,
  });
  const page = await context.newPage();
  const failures = [];
  const record = (failure) => {
    if (failures.length < 12) failures.push(failure);
  };
  page.on("pageerror", (error) => record({ pageError: error.message }));
  page.on("console", (message) => {
    if (message.type() === "error" && /preload|dynamically imported|stylesheet|loading chunk/i.test(message.text())) {
      record({ browserError: message.text() });
    }
  });
  page.on("requestfailed", (request) => {
    const url = new URL(request.url());
    if (url.origin === origin) record({ path: url.pathname, error: request.failure()?.errorText });
  });
  page.on("response", (response) => {
    if (response.url().startsWith(origin + "/assets/") && !response.ok()) {
      record({ path: new URL(response.url()).pathname, status: response.status() });
    }
  });

  let state;
  try {
    await page.goto(origin + "/index.html?source=live#" + route, { waitUntil: "domcontentloaded", timeout: 10000 });
    const login = page.getByLabel("Subject ID", { exact: true });
    const boundary = page.getByRole("heading", { name: "小房间遇到一点问题", exact: true });
    await login.or(boundary).first().waitFor({ timeout: 8000 });
    state = (await login.isVisible()) ? "LOGIN_READY" : "ERROR_BOUNDARY";
  } catch (error) {
    state = "STARTUP_FAILED";
    record({ startupError: error.message.split("\n", 1)[0] });
  } finally {
    await context.close();
  }
  return { route, width, sample, state, failures };
}

const browser = await chromium.launch({ args: [`--ignore-certificate-errors-spki-list=${spki}`] });
const results = [];
try {
  for (let sample = 0; sample < 4; sample++) {
    results.push(await probe(browser, { route: "memories", mobile: false, sample }));
  }
  for (let sample = 4; sample < 8; sample++) {
    const resultsForPair = await Promise.all([
      probe(browser, { route: "memories", mobile: false, sample }),
      probe(browser, { route: "chat", mobile: true, sample }),
    ]);
    results.push(...resultsForPair);
  }
} finally {
  await browser.close();
}
const report = JSON.stringify(results, null, 2) + "\n";
await writeFile(process.env.NANA_STARTUP_REPORT, report);
process.stdout.write(report);
if (results.some(({ state }) => state !== "LOGIN_READY")) process.exitCode = 1;
