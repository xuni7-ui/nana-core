/** Native bridge fixture only. Pairing material is generated in browser memory,
 * never a user's code or a real server request; no trace/video/screenshots. */
import { test, expect } from "@playwright/test";
test("native pairing can submit, explains invalid input and network errors, then opens chat", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const w = window as any;
    w.androidBridge = {};
    w.pairCalls = 0;
    w.pairFails = true;
    const envelope = () => ({
      contract: "nana-space-live/v2",
      realm: "PRODUCTION_SINGLE_SUBJECT",
      execution_authority: false,
      subject_id: "8acff4fb-2532-4a97-a4b7-e59e2ae2f797",
      lineage_binding: "a".repeat(64),
      owner_epoch: 1,
      as_of_us: 1,
      revision: 1,
      session_generation: 1,
      run_generation: "b".repeat(32),
      coverage: "NO_DATA",
      privacy_scope: ["PUBLIC", "PROJECT"],
      source_refs: [],
      capabilities: {},
      data: { roles: ["READER", "CONVERSATION"] },
    });
    w.Capacitor = {
      PluginHeaders: [
        {
          name: "NanaHost",
          methods: ["status", "launchRoute", "pair", "call"].map((name) => ({
            name,
            rtype: "promise",
          })),
        },
      ],
      nativePromise: async (_p: string, method: string, data: any) => {
        if (method === "status") return { paired: false };
        if (method === "launchRoute") return { page: "home" };
        if (method === "pair") {
          w.pairCalls++;
          w.pairFieldsValid =
            data.base === "https://synthetic-pairing-host.invalid:8443" &&
            data.subject_id === "8acff4fb-2532-4a97-a4b7-e59e2ae2f797" &&
            data.device_name === "这台安卓手机" &&
            data.code.length >= 24;
          if (w.pairFails) throw new Error("NETWORK_OR_EXECUTION_UNKNOWN");
          return envelope();
        }
        return envelope();
      },
    };
  });
  await page.goto("/index.html?source=live#home");
  await page.getByRole("button", {name: "已有配对码？", exact: true}).tap();
  const button = page.getByRole("button", { name: "安全连接", exact: true });
  await expect(button).toBeEnabled();
  await button.tap();
  await expect(page.getByRole("alert")).toContainText("Subject ID");
  await page
    .getByLabel("服务器 HTTPS 地址", { exact: true })
    .fill("https://synthetic-pairing-host.invalid:8443");
  await page
    .getByLabel("Subject ID", { exact: true })
    .fill("8acff4fb-2532-4a97-a4b7-e59e2ae2f797");
  await page.getByLabel("手机名称", { exact: true }).fill("这台安卓手机");
  await button.tap();
  await expect(page.getByRole("alert")).toContainText("24–128");
  expect(await page.evaluate(() => (window as any).pairCalls)).toBe(0);
  const ephemeralInput = async () =>
    page.evaluate(() => {
      const input = document.querySelector<HTMLInputElement>(
        'input[aria-label="一次性配对码"]',
      )!;
      const material = Array.from(
        crypto.getRandomValues(new Uint8Array(24)),
        (v) => v.toString(16).padStart(2, "0"),
      ).join("");
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )!.set!.call(input, material);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  await ephemeralInput();
  await expect(button).toBeEnabled();
  await button.tap();
  await expect(page.getByRole("alert")).toContainText("核验设备状态");
  expect(await page.evaluate(() => (window as any).pairCalls)).toBe(1);
  expect(await page.evaluate(() => (window as any).pairFieldsValid)).toBe(true);
  await page.evaluate(() => ((window as any).pairFails = false));
  await ephemeralInput();
  await button.tap();
  await expect(page).toHaveURL(/#chat$/);
  expect(await page.evaluate(() => (window as any).pairCalls)).toBe(2);
});

test("native password login distinguishes rejection from an interrupted connection", async ({page}) => {
  await page.addInitScript(() => {
    const w = window as typeof window & { androidBridge: object; Capacitor: object; loginCalls: unknown[] };
    w.androidBridge = {};
    w.loginCalls = [];
    w.Capacitor = {
      PluginHeaders: [{name: "NanaHost", methods: ["status", "launchRoute", "login"].map(name => ({name, rtype: "promise"}))}],
      nativePromise: async (_plugin: string, method: string, data: unknown) => {
        if (method === "status") return {paired: false};
        if (method === "launchRoute") return {page: "home"};
        if (method !== "login") throw new Error("UNEXPECTED_BRIDGE_CALL");
        w.loginCalls.push(data);
        throw new Error(w.loginCalls.length === 1 ? "SESSION_DENIED" : "NETWORK_OR_EXECUTION_UNKNOWN");
      },
    };
  });
  await page.setViewportSize({width: 390, height: 480});
  await page.goto("/index.html?source=live#home");
  const address = page.getByLabel("服务器 HTTPS 地址", {exact: true});
  const button = page.getByRole("button", {name: "登录并连接", exact: true});
  const alert = page.getByRole("alert");
  await address.fill("https://synthetic-host.invalid");
  await page.getByLabel("手机名称", {exact: true}).fill("合成测试手机");

  await button.tap();
  await expect.soft(alert).toContainText("请核对服务器口令");
  await expect(button).toBeEnabled();
  await expect(address).toBeEditable();
  await expect(page.locator("main")).not.toHaveAttribute("data-subject-id", /.+/);

  await address.fill("https://synthetic-host-corrected.invalid");
  await button.tap();
  await expect.soft(alert).toContainText("未能确认登录结果");
  await expect.soft(alert).not.toContainText(/配对码|旧码|原回执/);
  await expect(button).toBeEnabled();
  await expect(page.locator("main")).not.toHaveAttribute("data-subject-id", /.+/);
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  expect(await page.evaluate(() => (window as typeof window & {loginCalls: unknown[]}).loginCalls)).toEqual([
    {base: "https://synthetic-host.invalid", device_name: "合成测试手机"},
    {base: "https://synthetic-host-corrected.invalid", device_name: "合成测试手机"},
  ]);
});

test("web password login clears the editable field on rejection and interrupted transport", async ({page}) => {
  const api = "/api/nana-space/v2/";
  const submitted: string[] = [];
  await page.route(`**${api}**`, async route => {
    const request = route.request();
    if (new URL(request.url()).pathname === api + "session" && request.method() === "POST") {
      submitted.push(request.postDataJSON().password);
      if (submitted.length === 1) return route.fulfill({status: 401, json: {code: "SESSION_DENIED"}});
      return route.abort("connectionreset");
    }
    expect(request.method()).toBe("GET");
    return route.fulfill({status: 401, json: {code: "SESSION_REQUIRED"}});
  });
  await page.setViewportSize({width: 390, height: 480});
  await page.goto("/index.html?source=live#home");
  await page.getByLabel("Subject ID", {exact: true}).fill("synthetic-password-login-subject");
  const input = page.getByLabel("会话口令", {exact: true});
  const button = page.getByRole("button", {name: "安全连接", exact: true});
  const alert = page.getByRole("alert");
  const passwords = ["synthetic-retired-password", "synthetic-corrected-password"];
  for (const [index, hint] of ["请核对服务器口令", "未能确认登录结果"].entries()) {
    await input.fill(passwords[index]);
    await button.tap();
    await expect.soft(alert).toContainText(hint);
    await expect(input).toBeEditable();
    await expect(input).toHaveValue("");
    await expect(button).toBeEnabled();
    await expect(page.locator("main")).not.toHaveAttribute("data-subject-id", /.+/);
  }
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  const storage = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
  expect(passwords.every(password => !storage.includes(password))).toBe(true);
  await page.reload();
  await expect(input).toHaveValue("");
  expect(submitted).toEqual(passwords);
});
