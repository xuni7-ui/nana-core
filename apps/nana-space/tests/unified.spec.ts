import { test, expect, request, type Page, type Request } from "@playwright/test";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";

const isMessageWrite = (request: Request) =>
  /\/messages(?:\/stream)?$/.test(request.url()) && request.method() === "POST";
async function messageReceipt(page: Page, request: Request, state: "REJECTED" | "VERIFIED") {
  const id: string = request.postDataJSON().idempotency_key;
  let receipt;
  await expect.poll(async () => {
    const response = await page.request.get(`/api/nana-space/v2/receipts/${encodeURIComponent(id)}`);
    receipt = response.ok() ? await response.json() : undefined;
    return receipt?.data.state;
  }).toBe(state);
  return receipt;
}

test("Original host switches and rolls back one subject through exact release receipts", async ({page}, info) => {
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  test.skip(!target.release_switch_qualification, "Requires the explicit DEV alternate release fixture");
  await page.goto("/index.html?source=live#memories");
  await page.getByLabel("Subject ID", {exact:true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact:true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name:"安全连接", exact:true}).click();
  await expect(page.getByRole("button", {name:"查找更早记忆", exact:true})).toBeVisible();
  const note = `SYNTHETIC release preservation ${info.project.name}`;
  await page.getByRole("button", {name:"写一条备注", exact:true}).click();
  await page.getByLabel("记忆草稿内容").fill(note);
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  await page.getByRole("button", {name:"保存备注", exact:true}).click();
  await expect(page.getByText(note, {exact:true})).toBeVisible();
  await page.goto("/index.html?source=live#runtime");
  const releases = page.getByRole("region", {name:"宿主版本管理", exact:true});
  const active = releases.locator("code");
  const selection = releases.getByRole("combobox", {name:"目标版本", exact:true});
  await expect(active).toHaveText("owned-dev");
  const baseline = await (await page.request.get("/api/nana-space/v2/bootstrap")).json();
  const mutations: Array<[string, string, string]> = [];
  page.on("request", observed => {
    const part = new URL(observed.url()).pathname.split("/").at(-1);
    if (observed.method() !== "POST" || (part !== "confirmations" && part !== "operations")) return;
    const body = observed.postDataJSON();
    mutations.push([part, body.operation, body.release_id]);
  });
  let upgradeId = "";
  await page.route("**/api/nana-space/v2/host/operations", async route => {
    upgradeId = route.request().postDataJSON().idempotency_key;
    const response = await route.fetch();
    expect((await response.json()).data).toMatchObject({receipt_id:upgradeId, operation:"UPGRADE", state:"VERIFIED",
      result:{release_id:"alternate-dev", subject_id:target.subject_id}});
    await route.abort("failed");
  }, {times:1});
  await selection.selectOption("alternate-dev");
  page.once("dialog", async dialog => { expect(dialog.message()).toContain("alternate-dev"); await dialog.accept(); });
  await releases.getByRole("button", {name:"切换到目标版本", exact:true}).click();
  await expect(page.getByText("宿主操作的结果待确认，请核验原请求编号。", {exact:true})).toBeVisible();
  await page.reload();
  await expect(active).toHaveText("alternate-dev");
  const pending = page.getByRole("region", {name:"待核验宿主操作", exact:true});
  await expect(pending).toContainText(upgradeId);
  await pending.getByRole("button", {name:"核验宿主回执", exact:true}).click();
  await expect(pending).toHaveCount(0);
  await expect(page.getByText("最近操作 · 已完成", {exact:true})).toBeVisible();

  await selection.selectOption("owned-dev");
  page.once("dialog", async dialog => { expect(dialog.message()).toContain("owned-dev"); await dialog.accept(); });
  const rollback = page.waitForResponse(response => response.url().endsWith("/host/operations") && response.request().method() === "POST");
  await releases.getByRole("button", {name:"回退到目标版本", exact:true}).click();
  expect((await (await rollback).json()).data).toMatchObject({operation:"ROLLBACK", state:"VERIFIED",
    result:{release_id:"owned-dev", subject_id:target.subject_id, lineage_binding:target.lineage_binding}});
  await expect(active).toHaveText("owned-dev");
  const current = await (await page.request.get("/api/nana-space/v2/bootstrap")).json();
  expect(current.subject_id).toBe(baseline.subject_id);
  expect(current.lineage_binding).toBe(baseline.lineage_binding);
  expect(current.owner_epoch).toBeGreaterThan(baseline.owner_epoch);
  await page.goto("/index.html?source=live#memories");
  await expect(page.getByText(note, {exact:true})).toBeVisible();
  expect(mutations).toEqual([
    ["confirmations", "UPGRADE", "alternate-dev"], ["operations", "UPGRADE", "alternate-dev"],
    ["confirmations", "ROLLBACK", "owned-dev"], ["operations", "ROLLBACK", "owned-dev"],
  ]);
});

test("Original model configuration receipt survives refresh without another write", async ({page}) => {
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  await page.goto("/index.html?source=live#models");
  await page.getByLabel("Subject ID", {exact:true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact:true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name:"安全连接", exact:true}).click();
  const setup = page.getByRole("region", {name:"模型配置向导", exact:true});
  const save = setup.getByRole("button", {name:"保存模型配置", exact:true});
  await expect(save).toBeEnabled();
  let id = "", providerId = "";
  let writes = 0;
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/providers/commands")) writes++;
  });
  await page.route("**/providers/commands", async route => {
    const submitted = route.request().postDataJSON();
    id = submitted.idempotency_key;
    providerId = submitted.command.provider.provider_profile_id;
    const actual = await route.fetch();
    expect((await actual.json()).data).toMatchObject({
      receipt_id:id, operation:"PROVIDER_CONFIGURATION", state:"VERIFIED",
      result:{network_calls:0, live_permission_granted:false},
    });
    await route.abort("failed");
  }, {times:1});
  await save.click();
  await expect(setup.getByRole("button", {name:"核验并继续配置", exact:true})).toBeVisible();
  await page.reload();
  const recovery = page.getByRole("region", {name:"待核验宿主操作", exact:true});
  await expect(recovery).toContainText(id);
  const stored = await page.evaluate(() => sessionStorage.getItem("nana-space.host-attempt.v1"));
  expect(JSON.parse(stored!).attempts).toEqual([{id, operation:"PROVIDER_CONFIGURATION"}]);
  const confirmation = page.waitForResponse(response =>
    response.url().endsWith("/receipts/" + id) && response.request().method() === "GET");
  await recovery.getByRole("button", {name:"核验宿主回执", exact:true}).click();
  const result = (await (await confirmation).json()).data;
  expect(result).toMatchObject({receipt_id:id, operation:"PROVIDER_CONFIGURATION", state:"VERIFIED"});
  await expect(recovery).toHaveCount(0);
  await expect(page.getByText("最近操作 · 已完成", {exact:true})).toBeVisible();
  const settings = await page.request.get("/api/nana-space/v2/views/settings");
  const providers = (await settings.json()).data.provider_settings.providers;
  expect(providers.filter((provider: {provider_profile_id:string}) => provider.provider_profile_id === providerId)).toHaveLength(1);
  expect(writes).toBe(1);
});

test("V4 real connection rejects undispatched model calls and respects a topic boundary", async ({ page }, info) => {
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  await page.goto("/index.html?source=live#chat");
  await page.getByLabel("Subject ID", { exact: true }).fill(target.subject_id);
  await page.getByLabel("会话口令", { exact: true }).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", { name: "安全连接", exact: true }).click();
  const remember = page.getByLabel("记住这次共同经历", { exact: false });
  await expect(remember).not.toBeChecked();
  const draft = "PROJECT: source-backed current progress please";
  const composer = page.getByLabel("输入消息", { exact: true });
  const writes: Request[] = [];
  page.on("request", request => { if (isMessageWrite(request)) writes.push(request); });
  await composer.fill(draft);
  const receipt = page.waitForRequest(isMessageWrite);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  const rejected = await messageReceipt(page, await receipt, "REJECTED");
  expect(rejected.data.state).toBe("REJECTED");
  expect(rejected.data.dispatch_happened).toBe(false);
  await expect(page.getByText("这次未提交", { exact: false })).toBeVisible();
  await expect(composer).toHaveValue(draft);
  await page.getByRole("button", { name: "查看模型设置", exact: true }).click();
  await expect(page).toHaveURL(/#models$/);
  await page.evaluate(() => { location.hash = "chat"; });
  await expect(composer).toHaveValue(draft);
  expect(writes).toHaveLength(1);
  await composer.fill("先不聊这个话题");
  const boundary = page.waitForRequest(isMessageWrite);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  const respected = await messageReceipt(page, await boundary, "VERIFIED");
  expect(respected.data.state).toBe("VERIFIED");
  expect(respected.data.result.mode).toBe("RESPECT_BOUNDARY");
  await mkdir("test-results/unified-screens", { recursive: true });
  await page.screenshot({ path: `test-results/unified-screens/${info.project.name}-v4-chat.png`, fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
});

test("Original chat receipt recovers after a failed lookup without losing the current draft", async ({page}) => {
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  await page.goto("/index.html?source=live#chat");
  await page.getByLabel("Subject ID", {exact:true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact:true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name:"安全连接",exact:true}).click();
  const composer = page.getByRole("textbox", {name:"输入消息",exact:true});
  const send = page.getByRole("button", {name:"发送",exact:true});
  const log = page.getByRole("log", {name:"当前会话",exact:true});
  const original = "先不聊这个话题";
  await composer.fill(original);
  const previous = page.waitForRequest(isMessageWrite);
  await send.click();
  await messageReceipt(page, await previous, "VERIFIED");
  await expect(log.getByText("已收到", {exact:true})).toBeVisible();
  let id = "", sends = 0, checks = 0;
  page.on("request", request => { if (isMessageWrite(request)) sends++; });
  await page.route("**/api/nana-space/v2/messages{,/stream}", async route => {
    id = route.request().postDataJSON().idempotency_key;
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    await route.abort("failed");
  }, {times:1});
  await page.route("**/api/nana-space/v2/receipts/*", route => {
    expect(route.request().url().split('/').at(-1)).toBe(id);
    checks++;
    return checks === 1 ? route.abort("failed") : route.continue();
  });
  await composer.fill("SYNTHETIC original request with a lost response");
  await send.click();
  const verify = page.getByRole("button", {name:"核验这条回执",exact:true});
  await expect(verify).toBeVisible();
  const draft = "SYNTHETIC new unsent draft after response loss";
  await composer.fill(draft);
  await verify.click();
  await expect(page.getByText("暂时无法核验这条回执，请在连接恢复后重试。", {exact:true})).toBeVisible();
  await expect(composer).toHaveValue(draft);
  await expect(log.getByText(original, {exact:true})).toBeVisible();
  const read = page.waitForResponse(r => r.url().endsWith("/receipts/" + id) && r.ok());
  await verify.click();
  expect((await (await read).json()).data).toMatchObject({receipt_id:id,state:"REJECTED",dispatch_happened:false});
  await expect(verify).toHaveCount(0);
  await expect(composer).toHaveValue(draft);
  await expect(log.getByText(original, {exact:true})).toBeVisible();
  expect(sends).toBe(1);
  expect(checks).toBe(2);
});

test("Chat keeps the composer and conversation usable in a short tablet viewport", async ({page}, info) => {
  test.skip(info.project.name !== "phone-390", "Uses the existing touch Chromium project for tablet dimensions");
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  await page.setViewportSize({width:834, height:1194});
  await page.goto("/index.html?source=live#chat");
  await page.getByLabel("Subject ID", {exact:true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact:true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name:"安全连接", exact:true}).tap();
  const composer = page.getByRole("textbox", {name:"输入消息", exact:true});
  const log = page.getByRole("log", {name:"当前会话", exact:true});
  const send = page.getByRole("button", {name:"发送", exact:true});
  await expect(page.getByRole("button", {name:"查看模型设置", exact:true})).toBeVisible();
  await composer.tap();
  await composer.fill("SYNTHETIC tablet draft");
  await expect(send).toBeEnabled();
  await composer.tap();
  await expect(composer).toBeFocused();
  await page.setViewportSize({width:1024, height:450});
  await expect(composer).toBeFocused();
  await expect(composer).toHaveValue("SYNTHETIC tablet draft");
  await expect.poll(async () => (await log.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(130);
  await expect(send).toBeInViewport({ratio:1});
  await expect(page.getByRole("button", {name:"查看模型设置", exact:true})).toBeVisible();
  await expect(page.getByRole("button", {name:"搜索对话", exact:true})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await page.setViewportSize({width:1194, height:834});
  await expect(page.getByRole("button", {name:"回复用模", exact:true})).toBeVisible();
  await expect(composer).toHaveValue("SYNTHETIC tablet draft");
});

test("Public-only memory note uses the privacy choice displayed by the original host", async ({page}) => {
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  test.skip(!target.public_only_qualification, "Requires the explicit PUBLIC-only development session");
  await page.goto("/index.html?source=live#memories");
  await page.getByLabel("Subject ID", {exact:true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact:true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name:"安全连接", exact:true}).click();
  await expect(page.getByRole("button", {name:"查找更早记忆", exact:true})).toBeVisible();
  await page.getByRole("button", {name:"写一条备注", exact:true}).click();
  const text = "SYNTHETIC public note matches its visible scope";
  await page.getByLabel("记忆草稿内容").fill(text);
  const scope = page.getByLabel("备注保存范围", {exact:true});
  await expect(scope).toHaveValue("PUBLIC");
  await expect(scope.locator("option")).toHaveCount(1);
  const save = page.getByRole("button", {name:"保存备注", exact:true});
  await expect(save).toBeDisabled();
  const posted = page.waitForResponse(response =>
    response.url().endsWith("/memories/notes") && response.request().method() === "POST");
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  await save.click();
  const response = await posted;
  expect(response.request().postDataJSON()).toMatchObject({text, privacy_class:"PUBLIC", consent:true});
  expect(response.status()).toBe(200);
  expect((await response.json()).data.state).toBe("VERIFIED");
  await expect(page.getByText(text, {exact:true})).toBeVisible();
  await page.reload();
  await expect(page.getByText(text, {exact:true})).toBeVisible();
});

test("V3 real Core provider configuration, model route and backup receipt projection", async ({
  page,
}, info) => {
  const target = JSON.parse(
    await readFile(process.env.NANA_V2_TARGET!, "utf8"),
  );
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const results: any[] = [];
  page.on("response", async (r) => {
    if (r.url().endsWith("/providers/commands")) results.push(await r.json());
  });
  await page.goto("/index.html?source=live#models");
  await page.getByLabel("Subject ID", { exact: true }).fill(target.subject_id);
  await page
    .getByLabel("会话口令", { exact: true })
    .fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", { name: "安全连接", exact: true }).click();
  await expect(
    page.getByText("宿主已开放配置", { exact: false }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "添加供应商草稿", exact: true })
    .click();
  const suffix = info.project.name.replaceAll("-", "");
  await page
    .getByLabel("供应商配置 ID", { exact: true })
    .fill(`provider.${suffix}`);
  await page.getByLabel("模型配置 ID", { exact: true }).fill(`model.${suffix}`);
  await page
    .getByLabel("已确认的 Base URL", { exact: true })
    .fill("https://provider.example/v1");
  await page
    .getByLabel("远端 Model ID", { exact: true })
    .fill("synthetic.declared.not.called");
  await page.getByRole("button", { name: "应用新供应商", exact: true }).click();
  await expect.poll(() => results.length).toBe(1);
  expect(results[0].data.state).toBe("VERIFIED");
  await expect(
    page.getByRole("button", { name: "注册模型配置", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "注册模型配置", exact: true }).click();
  await expect.poll(() => results.length).toBe(2);
  expect(results[1].data.state).toBe("VERIFIED");
  await page.getByLabel("关闭供应商草稿", { exact: true }).click();
  const panel = page
    .locator(".v3-capability-card")
    .filter({
      has: page.getByRole("heading", { name: "文本与推理", exact: true }),
    });
  await panel.locator("summary").click();
  await panel
    .getByLabel("文本与推理 Primary", { exact: true })
    .selectOption(`model.${suffix}`);
  await panel.getByRole("button", { name: "应用此路由", exact: true }).click();
  await expect.poll(() => results.length).toBe(3);
  expect(results[2].data.state).toBe("VERIFIED");
  expect(
    results.every(
      (r) =>
        r.data.result.network_calls === 0 &&
        r.data.result.live_permission_granted === false,
    ),
  ).toBe(true);
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    )
    .toBe(true);
  await mkdir("test-results/unified-screens", { recursive: true });
  await page.screenshot({
    path: `test-results/unified-screens/${info.project.name}-models.png`,
    fullPage: true,
  });
  await page.goto("/index.html?source=live#backup");
  await expect(
    page.getByText("服务端回执投影", { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText("NOT_OBSERVED", { exact: false }).first(),
  ).toBeVisible();
  await page.goto("/index.html?source=live#runtime");
  const restart = page.getByRole("button", {name:"重启并核验同一身份", exact:true});
  await expect(restart).toBeEnabled();
  const beforeRestart = await (await page.request.get("/api/nana-space/v2/bootstrap")).json();
  let restartId = "";
  let restartWrites = 0;
  let restartReads = 0;
  page.on("request", observed => {
    const path = new URL(observed.url()).pathname;
    if (observed.method() === "POST" && path.endsWith("/host/operations")) restartWrites++;
    if (restartId && observed.method() === "GET" && path.endsWith(`/receipts/${restartId}`)) restartReads++;
  });
  // Exercise the real Core operation, then simulate loss of its reply in the browser.
  await page.route("**/api/nana-space/v2/host/operations", async route => {
    restartId = route.request().postDataJSON().idempotency_key;
    const response = await route.fetch();
    expect((await response.json()).data).toMatchObject({receipt_id:restartId, operation:"RESTART", state:"VERIFIED"});
    await route.abort("failed");
  }, {times:1});
  page.once("dialog", dialog => void dialog.accept());
  await restart.click();
  const pendingHost = page.getByRole("region", {name:"待核验宿主操作",exact:true});
  await expect(page.getByText("宿主操作的结果待确认，请核验原请求编号。", {exact:true})).toBeVisible();
  await expect(pendingHost).toBeVisible();
  await expect(pendingHost).toContainText(restartId);
  await page.reload();
  await expect(pendingHost).toContainText(restartId);
  expect(restartWrites).toBe(1);
  expect(restartReads).toBe(0);
  await pendingHost.getByRole("button", {name:"核验宿主回执",exact:true}).click();
  await expect(pendingHost).toHaveCount(0);
  await expect(page.getByText("最近操作 · 已完成", {exact:true})).toBeVisible();
  expect(restartWrites).toBe(1);
  expect(restartReads).toBe(1);
  await expect.poll(async () => {
    const response = await page.request.get("/api/nana-space/v2/bootstrap");
    return response.ok() ? (await response.json()).owner_epoch : -1;
  }, {timeout:15000}).toBeGreaterThan(beforeRestart.owner_epoch);
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", target.subject_id);
  await page.reload();
  await expect(pendingHost).toHaveCount(0);
  const receiptLookup = page.getByRole("region", {name:"按编号核验操作",exact:true});
  await receiptLookup.getByRole("textbox", {name:"原请求编号",exact:true}).fill(results[2].data.receipt_id);
  await receiptLookup.getByRole("button", {name:"核验原请求",exact:true}).click();
  await expect(receiptLookup.getByRole("status")).toContainText("已核验");
  await page.goto("/index.html?source=live#models");
  await panel.locator("summary").click();
  await expect(panel.getByLabel("文本与推理 Primary", {exact:true})).toHaveValue(`model.${suffix}`);

  const otherClient = await request.newContext({baseURL:target.origin, ignoreHTTPSErrors:true});
  try {
    const login = await otherClient.post("/api/nana-space/v2/session", {
      headers:{Origin:target.origin}, data:{subject_id:target.subject_id,password:"TEST_ONLY_NOT_SECRET_web_password"},
    });
    expect(login.ok()).toBe(true);
    const view = await otherClient.get("/api/nana-space/v2/views/settings");
    expect(view.ok()).toBe(true);
    const configuration = await view.json();
    expect(configuration.subject_id).toBe(target.subject_id);
    expect(configuration.data.provider_settings.routes).toContainEqual(expect.objectContaining({
      operation:"COGNITION", primary_model_profile_id:`model.${suffix}`,
    }));
  } finally {
    await otherClient.dispose();
  }
  expect(errors).toEqual([]);
  expect(
    await page.evaluate(() =>
      Object.entries(localStorage).some(([k, v]) =>
        /token|password|secret|refresh/i.test(k + v),
      ),
    ),
  ).toBe(false);
});

test("explicit private context uses the real Core and current device scope", async ({ page }, info) => {
  const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET!, "utf8"));
  test.skip(!target.private_context_qualification, "Explicit synthetic private-context harness required");
  await page.goto("/index.html?source=live#chat");
  await page.getByLabel("Subject ID", {exact: true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact: true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name: "安全连接", exact: true}).click();
  const personal = page.getByLabel("本次包含个人内容", {exact: false});
  await expect(personal).not.toBeChecked();
  await personal.check();
  await page.getByLabel("记住这次共同经历", {exact: false}).check();
  await page.getByLabel("输入消息", {exact: true}).fill("先不聊这个话题");
  const request = page.waitForResponse(r => r.url().endsWith("/messages") && r.request().method() === "POST");
  await page.getByRole("button", {name: "发送", exact: true}).click();
  const response = await request, result = await response.json();
  expect(response.request().postDataJSON().privacy_class).toBe("PERSONAL");
  expect(result.data.state).toBe("VERIFIED");
  expect(result.data.result.raw_body_persisted).toBe(true);
  const projected = page.waitForResponse(r => r.url().endsWith("/views/memories"));
  await page.goto("/index.html?source=live#memories");
  const projection = await projected;
  const data = await projection.json();
  expect(data.privacy_scope).toContain("PERSONAL");
  expect(data.data.memories.some((m: any) => m.memory_id === result.data.result.message_memory_id && m.privacy_class === "PERSONAL")).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await mkdir("test-results/private-screens", {recursive: true});
  await page.screenshot({path: `test-results/private-screens/${info.project.name}-private-memory.png`, fullPage: true});
});

test("V4 real Core runtime budget saves through TLS Web without a model call or restart",async({page},info)=>{
  const target=JSON.parse(await readFile(process.env.NANA_V2_TARGET!,"utf8"));
  expect(target.runtime_budget_qualification).toBe(true);
  const errors:string[]=[],writes:string[]=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{if(request.method()!=='GET')writes.push(new URL(request.url()).pathname);});
  await page.goto('/index.html?source=live#models');
  await page.getByLabel('Subject ID',{exact:true}).fill(target.subject_id);
  await page.getByLabel('会话口令',{exact:true}).fill('TEST_ONLY_NOT_SECRET_web_password');
  await page.getByRole('button',{name:'安全连接',exact:true}).click();
  await expect(page.locator('.next-setup')).toBeVisible();
  const before=await(await page.request.get('/api/nana-space/v2/providers/runtime')).json();
  expect(before.subject_id).toBe(target.subject_id);
  expect(before.data.network_calls).toBe(0);
  const cookie=(await page.context().cookies()).find(c=>c.name==='__Host-nana_v2');
  expect(cookie?.httpOnly).toBe(true);expect(cookie?.secure).toBe(true);expect(cookie?.sameSite).toBe('Strict');
  const setup=page.locator('.next-setup');
  const providerSaved=page.waitForResponse(response=>response.url().endsWith('/providers/commands')
    && response.request().method()==='POST' && response.request().postDataJSON().command.operation==='UPSERT_PROVIDER');
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  const profileResponse=await providerSaved;
  expect((await profileResponse.json()).data.state).toBe('VERIFIED');
  const pid=profileResponse.request().postDataJSON().command.provider.provider_profile_id;
  await expect(setup).toContainText('供应商与模型已保存');
  const panel=page.getByLabel('模型运行预算',{exact:true});
  await expect(panel).toBeVisible();
  await panel.getByLabel('连接服务商',{exact:true}).selectOption(pid);
  const day=7+['desktop','phone-360','phone-390','phone-412'].indexOf(info.project.name);
  await panel.getByLabel('每日请求上限',{exact:true}).fill(String(day));
  const save=panel.getByRole('button',{name:'保存运行预算',exact:true});
  await expect(save).toBeDisabled();
  await panel.getByRole('checkbox',{name:'后台按需使用模型',exact:true}).check();
  await panel.getByRole('checkbox',{name:/我允许向 api.deepseek.com/}).check();
  let value;
  if(info.project.name.startsWith('phone-')){
    let originalId='';
    await page.route('**/api/nana-space/v2/providers/runtime', async route=>{
      if(route.request().method()!=='POST')return route.fallback();
      originalId=route.request().postDataJSON().idempotency_key;
      value=await (await route.fetch()).json();
      await route.abort('failed');
    });
    await save.click();
    await expect(page.getByText('最近操作 · 待确认',{exact:true})).toBeVisible();
    await expect(panel.getByRole('button',{name:'前往宿主管理',exact:true})).toHaveCount(0);
    await page.reload();
    const pending = page.getByRole('region', {name:'待核验宿主操作', exact:true});
    await expect(pending).toContainText(originalId);
    await expect(panel.getByRole('button',{name:'前往宿主管理',exact:true})).toHaveCount(0);
    const checked=page.waitForResponse(response=>response.url().endsWith(`/receipts/${originalId}`) && response.request().method()==='GET');
    await pending.getByRole('button',{name:'核验宿主回执',exact:true}).click();
    expect((await (await checked).json()).data).toMatchObject({receipt_id:originalId,
      operation:'PROVIDER_RUNTIME_CONFIGURATION',state:'VERIFIED'});
    await expect(pending).toHaveCount(0);
  }else{
    const changed=page.waitForResponse(response=>response.url().endsWith('/providers/runtime') && response.request().method()==='POST');
    await save.click();
    value=await (await changed).json();
    await expect(page.getByText('运行预算、连接与后台模型设置已保存。请明确重启以应用；重启前仍使用原设置，尚未因保存调用模型。',{exact:true})).toBeVisible();
  }
  expect(value.subject_id).toBe(target.subject_id);
  expect(value.lineage_binding).toBe(target.lineage_binding);
  expect(value.data.state).toBe('VERIFIED');
  expect(value.owner_epoch).toBe(before.owner_epoch);
  expect(value.data.result).toMatchObject({provider_profile_id:pid,provider_host:'api.deepseek.com',
    runtime_applied:false,restart_required:true,network_calls:0,credential_resolved:false,subject_history_changed:false,background_cognition_enabled:true,
    existing_mission_caps_preserved:true,live_model_test:'NOT_RUN'});
  await panel.getByRole('button',{name:'前往宿主管理',exact:true}).click();
  await expect(page).toHaveURL(/#runtime$/);
  await expect(page.locator('#runtime-host-controls')).toBeFocused();
  await expect(page.getByRole('button',{name:'重启并核验同一身份',exact:true})).toBeEnabled();
  await page.goto('/index.html?source=live#models');
  await page.reload();
  await expect(page.getByLabel('模型运行预算',{exact:true}).getByLabel('每日请求上限',{exact:true})).toHaveValue(String(day));
  const current=await(await page.request.get('/api/nana-space/v2/providers/runtime')).json();
  expect(current.subject_id).toBe(target.subject_id);expect(current.lineage_binding).toBe(target.lineage_binding);
  expect(current.data.background_cognition_enabled).toBe(true);
  await expect(page.getByLabel('模型运行预算',{exact:true}).getByRole('checkbox',{name:'后台按需使用模型',exact:true})).toBeChecked();
  expect(current.data.provider_hosts).toContain('api.deepseek.com');
  expect(current.data.limits.total_calls).toBe(before.data.limits.total_calls);
  expect(current.data.limits.total_reserved_cost_micro).toBe(before.data.limits.total_reserved_cost_micro);
  expect(current.data.network_calls).toBe(0);
  expect(writes.filter(path=>path.endsWith('/providers/runtime'))).toHaveLength(1);
  expect(writes.some(path=>['/messages','/providers/credential','/host/confirmations','/host/operations'].some(end=>path.endsWith(end)))).toBe(false);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  expect(errors).toEqual([]);
});

test("V4 real Core model setup resumes its original receipt after lost ACK",async({page})=>{
  const target=JSON.parse(await readFile(process.env.NANA_V2_TARGET!,"utf8"));
  const errors:string[]=[],commands:Record<string,any>[]=[],writes:string[]=[];
  let receiptId='',receiptReads=0;
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{
    const path=new URL(request.url()).pathname;
    if(request.method()==='GET' && path.endsWith('/receipts/'+receiptId))receiptReads++;
    if(request.method()!=='GET')writes.push(path);
  });
  // Fault injection only: each POST reaches the actual TLS BFF/Core and its
  // real ledger. Drop exactly the first successful ACK; fabricate no result.
  await page.route('**/api/nana-space/v2/providers/commands',async route=>{
    commands.push(route.request().postDataJSON());
    const response=await route.fetch(),value=await response.json();
    expect(value.data.state).toBe('VERIFIED');
    if(commands.length===1){receiptId=value.data.receipt_id;return route.abort('failed');}
    return route.fulfill({response});
  });
  await page.goto('/index.html?source=live#models');
  await page.getByLabel('Subject ID',{exact:true}).fill(target.subject_id);
  await page.getByLabel('会话口令',{exact:true}).fill('TEST_ONLY_NOT_SECRET_web_password');
  await page.getByRole('button',{name:'安全连接',exact:true}).click();
  const setup=page.locator('.next-setup');await expect(setup).toBeVisible();
  const before=await(await page.request.get('/api/nana-space/v2/views/settings')).json();
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  await expect(setup.getByRole('button',{name:'核验并继续配置',exact:true})).toBeEnabled();
  expect(commands).toHaveLength(1);
  await setup.getByRole('button',{name:'核验并继续配置',exact:true}).click();
  await expect(setup).toContainText('供应商与模型已保存');
  expect(receiptReads).toBe(1);expect(commands).toHaveLength(2);
  expect(commands.map(body=>body.command.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
  const pid=commands[0].command.provider.provider_profile_id,mid=commands[1].command.model.model_profile_id;
  expect(commands[1].command.model.provider_profile_id).toBe(pid);
  const after=await(await page.request.get('/api/nana-space/v2/views/settings')).json();
  expect(after.subject_id).toBe(target.subject_id);expect(after.lineage_binding).toBe(target.lineage_binding);
  expect(after.owner_epoch).toBe(before.owner_epoch);
  const settings=after.data.provider_settings,prior=before.data.provider_settings;
  expect(settings.providers.length).toBe(prior.providers.length+1);
  expect(settings.models.length).toBe(prior.models.length+1);
  expect(settings.providers.filter((p:any)=>p.provider_profile_id===pid)).toHaveLength(1);
  expect(settings.models.filter((m:any)=>m.model_profile_id===mid)).toHaveLength(1);
  expect(settings.routes).toEqual(prior.routes);
  expect(writes.some(path=>['/messages','/providers/credential','/providers/models','/host/operations','/host/confirmations'].some(end=>path.endsWith(end)))).toBe(false);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  expect(errors).toEqual([]);
});

test("V4 real TLS queued sequence preserves three original C inputs in one reply",async({page})=>{
  const target=JSON.parse(await readFile(process.env.NANA_V2_TARGET!,"utf8"));
  expect(target.synthetic_sequence_qualification).toBe(true);
  const marker=join(dirname(process.env.NANA_V2_TARGET!),'release.fixture');
  expect(target.synthetic_release_marker).toBe(marker);
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto('/index.html?source=live#chat');
  await page.getByLabel('Subject ID',{exact:true}).fill(target.subject_id);
  await page.getByLabel('会话口令',{exact:true}).fill('TEST_ONLY_NOT_SECRET_web_password');
  await page.getByRole('button',{name:'安全连接',exact:true}).click();
  const input=page.getByLabel('输入消息');await expect(input).toBeEnabled();
  const before=await(await page.request.get('/api/nana-space/v2/bootstrap')).json();
  expect(before.capabilities.conversation_sequence).toBe(true);
  expect(before.data.host.owner_managed).toBe(false); // Explicit in-process qualification owner.
  await input.fill('SYNTHETIC first stream held for queued inputs');
  await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByLabel('生成中的临时回复',{exact:true})).toBeVisible();
  for(const text of ['SYNTHETIC first additional fact','SYNTHETIC second additional fact','SYNTHETIC third additional fact']){
    await input.fill(text);await page.getByRole('button',{name:'发送',exact:true}).click();
  }
  await expect(page.getByRole('button',{name:'取消这条待发消息'})).toHaveCount(3);
  const completed=page.waitForResponse(response=>response.url().endsWith('/messages/sequence') && response.request().method()==='POST');
  await writeFile(marker,'release');
  const response=await completed,value=await response.json(),body=response.request().postDataJSON();
  expect(response.status()).toBe(200);expect(value.data.state).toBe('VERIFIED');
  expect(value.subject_id).toBe(target.subject_id);expect(value.lineage_binding).toBe(target.lineage_binding);
  expect(value.owner_epoch).toBe(before.owner_epoch);
  expect(body.messages).toHaveLength(3);
  expect(value.data.result.coalesced).toBe(true);expect(value.data.result.external_delivery).toBe(false);
  const rows=value.data.result.results;
  expect(rows.map((r:any)=>r.client_message_id)).toEqual(body.messages.map((r:any)=>r.client_message_id));
  expect(rows.slice(0,2).every((r:any)=>r.text===null && r.render_state==='DEFERRED_TO_CONTINUATION')).toBe(true);
  expect(rows[2].respond_to_memory_ids).toEqual(rows.map((r:any)=>r.message_memory_id));
  await expect(page.locator('.live-reply').filter({hasText:'SYNTHETIC combined response to 3'})).toHaveCount(1);
  await expect(page.locator('.live-reply')).toHaveCount(2);
  await expect(page.getByText('回应见下方',{exact:true})).toHaveCount(2);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain('SYNTHETIC first additional fact');
  expect(errors).toEqual([]);
});

test('V4 real TLS concurrent continuation replaces an unsent draft using original C sources',async({page})=>{
  const target=JSON.parse(await readFile(process.env.NANA_V2_TARGET!,'utf8'));
  expect(target.synthetic_continuation_qualification).toBe(true);
  const marker=join(dirname(process.env.NANA_V2_TARGET!),'release.fixture');
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto('/index.html?source=live#chat');
  await page.getByLabel('Subject ID',{exact:true}).fill(target.subject_id);
  await page.getByLabel('会话口令',{exact:true}).fill('TEST_ONLY_NOT_SECRET_web_password');
  await page.getByRole('button',{name:'安全连接',exact:true}).click();
  const input=page.getByLabel('输入消息');await expect(input).toBeEnabled();
  const before=await(await page.request.get('/api/nana-space/v2/bootstrap')).json();
  expect(before.capabilities.conversation_continuation).toBe(true);
  expect(before.data.host.owner_managed).toBe(false);
  const rootResponse=page.waitForResponse(r=>r.url().endsWith('/messages/stream') && r.request().method()==='POST');
  await input.fill('SYNTHETIC TLS original thought before a new fact');
  await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByLabel('生成中的临时回复',{exact:true})).toBeVisible();
  const rootHttp=await rootResponse,rootBody=rootHttp.request().postDataJSON();
  const childRequest=page.waitForRequest(r=>r.url().endsWith('/messages') && r.method()==='POST');
  const childResponse=page.waitForResponse(r=>r.url().endsWith('/messages') && r.request().method()==='POST');
  await input.fill('SYNTHETIC TLS added fact while the draft is still unsent');
  await page.getByRole('button',{name:'发送',exact:true}).click();
  const childBody=(await childRequest).postDataJSON();
  expect(childBody.continuation_of).toBe(rootBody.client_request_id);
  expect(childBody.client_request_id).not.toBe(rootBody.client_request_id);
  await expect.poll(async()=>{
    const response=await page.request.get('/api/nana-space/v2/receipts/'+childBody.idempotency_key);
    return response.ok()?(await response.json()).data.state:null;
  }).toBe('RUNNING');
  await expect(page.getByLabel('生成中的临时回复',{exact:true})).toHaveCount(0);
  await writeFile(marker,'release');
  const childHttp=await childResponse,child=(await childHttp.json()).data;
  // The SDK cancels its NDJSON reader after the terminal frame. Chromium then
  // need not retain that response body for DevTools; independently read the
  // same original receipt, and require the UI to have accepted its stream below.
  await expect.poll(async()=>{
    const row=await page.request.get('/api/nana-space/v2/receipts/'+rootBody.idempotency_key);
    return row.ok()?(await row.json()).data.state:null;
  }).toBe('VERIFIED');
  const root=(await(await page.request.get('/api/nana-space/v2/receipts/'+rootBody.idempotency_key)).json()).data;
  expect(rootHttp.status()).toBe(200);expect(childHttp.status()).toBe(200);
  expect(root.state).toBe('VERIFIED');expect(child.state).toBe('VERIFIED');
  expect(root.result.text).toBeNull();expect(root.result.reply_response_id).toBeNull();
  expect(root.result.render_state).toBe('DEFERRED_TO_CONTINUATION');
  expect(child.result.respond_to_memory_ids).toEqual([root.result.message_memory_id,child.result.message_memory_id]);
  expect(child.result.reply_response_id).toBeTruthy();expect(child.result.external_delivery).toBe(false);
  await expect(page.locator('.live-reply').filter({hasText:'SYNTHETIC combined response to 2'})).toHaveCount(1);
  await expect(page.locator('.live-reply')).toHaveCount(1);
  await expect(page.getByText('回应见下方',{exact:true})).toHaveCount(1);
  const saved=(await(await page.request.get('/api/nana-space/v2/receipts/'+childBody.idempotency_key)).json()).data;
  expect(saved.result).toEqual(child.result);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain('SYNTHETIC TLS added fact');
  expect(errors).toEqual([]);
});
