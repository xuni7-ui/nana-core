/** SYNTHETIC_HTTP_FIXTURE only. No real Provider, canonical Subject or cloud service.
 * The original BFF/Keystore qualifications are reported separately by v2.spec.ts.
 */
import { test, expect, type Page, type Route } from "@playwright/test";
import { createHash } from "node:crypto";
import { mkdir } from "node:fs/promises";

const API = "/api/nana-space/v2/";
const SUBJECT = "SYNTHETIC-V3-UI-SUBJECT";
const PRIVATE_MARKER = "SYNTHETIC_EPHEMERAL_BODY_NOT_PRIVATE_DATA";
const MEMORY_A = "SYNTHETIC 项目备注：原始来源校验完成";
const MEMORY_B = "SYNTHETIC 兴趣备注：研究公开星图";
const providerSettings = {
  schema_version: 1,
  revision: 4,
  execution_authority: false,
  storage_class: "HOST_LOCAL_NOT_SUBJECT_MEMORY",
  providers: [
    {
      provider_profile_id: "provider-a",
      display_name: "SYNTHETIC Text Resource",
      protocol: "OPENAI_COMPATIBLE_CHAT",
      base_url: "https://provider-a.example/v1",
      locality: "REMOTE",
      enabled: true,
      secret_state: "MISSING",
      permitted_privacy: ["PUBLIC", "PROJECT"],
      default_timeout_ms: 15000,
      default_cost_ceiling: 1000,
    },
    {
      provider_profile_id: "provider-b",
      display_name: "SYNTHETIC Vision Resource",
      protocol: "OPENAI_COMPATIBLE_CHAT",
      base_url: "https://provider-b.example/v1",
      locality: "REMOTE",
      enabled: true,
      secret_state: "UNCONFIGURED",
      permitted_privacy: ["PUBLIC", "PROJECT"],
      default_timeout_ms: 10000,
      default_cost_ceiling: 1000,
    },
  ],
  models: [
    {
      model_profile_id: "a-text",
      provider_profile_id: "provider-a",
      remote_model_id: "fixture-text",
      model_version: "test-only",
      operations: ["COGNITION"],
      input_modalities: ["TEXT"],
      output_modalities: ["TEXT"],
      context_limit: 8192,
      output_limit: 1024,
      enabled: true,
    },
    {
      model_profile_id: "b-vision",
      provider_profile_id: "provider-b",
      remote_model_id: "fixture-vision",
      model_version: "test-only",
      operations: ["VISION"],
      input_modalities: ["TEXT", "IMAGE"],
      output_modalities: ["TEXT"],
      context_limit: 8192,
      output_limit: 1024,
      enabled: true,
    },
  ],
  routes: [
    {
      operation: "COGNITION",
      primary_model_profile_id: "a-text",
      fallback_model_profile_ids: [],
      enabled: true,
      timeout_ceiling_ms: 15000,
      cost_ceiling: 1000,
    },
  ],
};
interface MockState {
  run: string;
  watermark: string;
  loggedIn: boolean;
  revision: number;
  requests: { method: string; path: string }[];
  views: string[];
  abortMessage: boolean;
  streamInterrupted?: boolean;
  delayMessage: boolean;
  messageRoute?: Route;
  messageRoutes?: Route[];
  messageBodies?: Record<string, unknown>[];
  privacyScope?: string[];
  delayMemories: boolean;
  memoryRoute?: Route;
  delayPair?: boolean;
  pairRoute?: Route;
  delayConfirmation?: boolean;
  confirmationRoute?: Route;
  capabilities?: Record<string, unknown>;
  providerStatus?: Record<string, unknown>;
  roles?: string[];
  history?: Record<string, unknown>;
  historyWatermark?: string;
  shares?: Record<string, unknown>;
  biliHistory?: Record<string, unknown>;
  catalogEnabled?: boolean;
  catalogProtocol?: string;
  catalogTruncated?: boolean;
  catalogPaged?: boolean;
  catalogNative?: boolean;
  catalogAfterIds?: string[];
  catalogMissingEcho?: boolean;
  memorySearchRows?: Record<string,unknown>[];
  lifeItems?: Record<string,unknown>[];
  noteRows?: Record<string,unknown>[];
  noteUnknown?: boolean;
  noteReject?: boolean;
  noteResolved?: boolean;
  noteReceipts?: Record<string,string>;
}
function envelope(state: MockState, data: Record<string, unknown>) {
  return {
    contract: "nana-space-live/v2",
    realm: "OWNED_DEVELOPMENT_ONLY",
    execution_authority: false,
    subject_id: SUBJECT,
    lineage_binding: "a".repeat(64),
    owner_epoch: 3,
    as_of_us: 1793026800000000,
    revision: state.revision,
    session_generation: 1,
    run_generation: state.run,
    coverage: "CURRENT",
    privacy_scope: state.privacyScope || ["PUBLIC", "PROJECT"],
    source_refs: ["SYNTHETIC_HTTP_FIXTURE"],
    capabilities: state.capabilities || {},
    data,
  };
}
const host = {
  process_ready: true,
  owner_epoch: 3,
  state: "ACTIVE",
  same_subject: true,
  queue_depth: 0,
};
function viewData(state: MockState, source: string) {
  return {
    host,
    privacy_watermark: state.watermark,
    items: state.lifeItems || [
      {
        section: source === "home" ? "activities" : source,
        state: "VERIFIED",
        category: `SYNTHETIC ${source} source record`,
        reference: `fixture:${source}:1`,
        source_memory_ids: ["fixture-memory-a"],
      },
    ],
    memories:
      source === "memories"
        ? state.noteRows || [
            {
              memory_id: "fixture-memory-a",
              text: MEMORY_A,
              memory_type: "NOTE",
              privacy_class: "PROJECT",
              epistemic_kind: "USER_PROVIDED",
              assessment: "SYNTHETIC_ONLY",
              source_evidence_id: "fixture-source-project",
              created_at_us: 1793026800000000,
            },
            {
              memory_id: "fixture-memory-b",
              text: MEMORY_B,
              memory_type: "PREFERENCE",
              privacy_class: "PUBLIC",
              epistemic_kind: "RAW_OBSERVATION",
              assessment: "SYNTHETIC_ONLY",
              source_evidence_id: "fixture-source-world",
              created_at_us: 1792940400000000,
            },
          ]
        : [],
    ...(source === "settings" ? { provider_settings: state.catalogEnabled ? {
      ...providerSettings,
      providers: [{...providerSettings.providers[0], provider_profile_id:"provider.catalog", revision:1,
        ...(state.catalogNative ? {protocol:"ANTHROPIC"} : state.catalogProtocol ? {protocol:state.catalogProtocol} : {})}],
      models: [], routes: [],
    } : providerSettings } : {}),
    ...(source === "devices"
      ? { surfaces: [{ platform: "SYNTHETIC_WEB", state: "BOUND_FIXTURE" }] }
      : {}),
  };
}
async function installMock(page: Page): Promise<MockState> {
  const state: MockState = {
    run: "b".repeat(32),
    watermark: "fixture-privacy-1",
    loggedIn: true,
    revision: 10,
    requests: [],
    views: [],
    abortMessage: false,
    delayMessage: false,
    delayMemories: false,
  };
  await page.route(`**${API}**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.split(API)[1];
    const method = request.method();
    state.requests.push({ method, path });
    const ok = (data: Record<string, unknown>) =>
      route.fulfill({ status: 200, json: envelope(state, data) });
    if (!state.loggedIn && path !== "session")
      return route.fulfill({ status: 401, json: { code: "SESSION_REQUIRED" } });
    if (path === "session" && method === "DELETE") {
      state.loggedIn = false;
      return ok({ cleared: true });
    }
    if (path === "bootstrap")
      return ok({
        roles: state.roles || ["READER", "CONVERSATION", "MANAGER", "HOST_ADMIN"],
        host,
        ...(state.providerStatus ? {provider:state.providerStatus} : {}),
        csrf: "TEST_ONLY_NOT_SECRET_CSRF_BOUNDARY_00000000",
      });
    if (path === "conversation/history") return ok({...state.history, privacy_watermark: state.historyWatermark || state.watermark});
    if (path === "life/shares") return ok({...state.shares, privacy_watermark: state.watermark});
    if (path === "platform/bilibili") return ok(state.biliHistory || {items: []});
    if (path === "providers/credentials") return ok({vault: {configured: true, storage: "HOST_LOCAL_AES_256_GCM", revision: 7, credential_persisted: true}, profiles: []});
    if (path === "providers/models" && state.catalogEnabled) {
      const catalogBinding={provider_profile_id:"provider.catalog",profile_revision:1};
      const after=new URL(request.url()).searchParams.get("after_id");
      (state.catalogAfterIds ??= []).push(after || "");
      if (state.catalogPaged) return ok({...catalogBinding,models:[after && !state.catalogMissingEcho ? "native.second" : "native.first"],truncated:!after || state.catalogMissingEcho===true,
        ...(after && !state.catalogMissingEcho ? {continued_after_id:after} : {next_after_id:"native.first"}), retry_after_ms:after ? 0 : 1000,
        qualification:"NOT_ESTABLISHED",inference_calls:0});
      return ok({...catalogBinding,models:["catalog.new"], truncated:state.catalogTruncated===true, qualification:"NOT_ESTABLISHED", inference_calls:0});
    }
    if (path === "memories/search" && method === "POST") return ok({memories:state.memorySearchRows || [], privacy_watermark:state.watermark, limit:64});
    if (path === "memories/notes" && method === "POST" && state.capabilities?.memory_notes===true) {
      if(state.noteReject)return route.fulfill({status:409,json:{code:"REVISION_CONFLICT"}});
      const body=request.postDataJSON();
      const mid="fixture-note-"+body.client_request_id;
      state.noteRows=[{memory_id:mid,text:body.text,memory_type:"SEMANTIC",epistemic_kind:"STATEMENT",assessment:"CURRENT",privacy_class:body.privacy_class,source_evidence_id:"fixture-note-source",created_at_us:1793026800000000,user_provided_note:true},...(state.noteRows||[]).filter(r=>r.memory_id!==body.target_id)];
      state.noteReceipts={...state.noteReceipts,[body.client_request_id]:mid};state.revision++;
      if(state.noteUnknown)return route.abort("failed");
      return ok({receipt_id:body.client_request_id,state:"VERIFIED",dispatch_happened:true,result:{state:"USER_NOTE_SAVED",memory_id:mid,nana_lived_experience:false}});
    }
    if (path.startsWith("views/")) {
      const source = path.slice(6);
      state.views.push(source);
      if (source === "memories" && state.delayMemories) {
        state.memoryRoute = route;
        return;
      }
      return ok(viewData(state, source));
    }
    if (path === "devices/offers" && method === "POST" && state.delayPair) {
      state.pairRoute = route;
      return;
    }
    if (
      path === "host/confirmations" &&
      method === "POST" &&
      state.delayConfirmation
    ) {
      state.confirmationRoute = route;
      return;
    }
    if (path === "commands" && method === "POST") {
      const body=request.postDataJSON();
      return ok({receipt_id:body.idempotency_key,client_request_id:body.client_request_id,operation:body.operation,
        state:"VERIFIED",dispatch_happened:true,no_retry:true,result:{subject_desire_rewritten:false}});
    }
    if (path === "messages/stream" && method === "POST" && state.capabilities?.chat_streaming === true) {
      const body = request.postDataJSON();
      (state.messageBodies ||= []).push(body);
      const frames = [{event:"progress",message_id:body.client_request_id,sequence:1,
        data:envelope(state,{state:"PROVISIONAL_MODEL_DRAFT",text:"SYNTHETIC 临时生成文字"})}];
      if (!state.streamInterrupted) frames.push({event:"receipt",message_id:body.client_request_id,
        data:envelope(state,{receipt_id:body.idempotency_key,client_request_id:body.client_request_id,
          operation:"MESSAGE",no_retry:true,state:"VERIFIED",dispatch_happened:true,
          result:{text:"SYNTHETIC 最终核验回复"}})} as typeof frames[number]);
      return route.fulfill({status:200,contentType:"application/x-ndjson",body:frames.map(v=>JSON.stringify(v)).join("\n")+"\n"});
    }
    if (path === "messages" && method === "POST") {
      (state.messageBodies ||= []).push(request.postDataJSON());
      if (state.abortMessage) return route.abort("failed");
      if (state.delayMessage) {
        state.messageRoute = route;
        (state.messageRoutes ||= []).push(route);
        return;
      }
      const body = request.postDataJSON();
      return ok({
        receipt_id: body.client_request_id,
        state: "VERIFIED",
        dispatch_happened: true,
        result: {
          text: `${PRIVATE_MARKER}\n\n**SYNTHETIC** Markdown\n\n\`\`\`ts\nconst status = 'fixture';\n\`\`\``,
          provider_state: "SYNTHETIC_HTTP_FIXTURE_NO_MODEL_CALL",
        },
      });
    }
    if (path.startsWith("receipts/"))
      return ok({
        receipt_id: path.slice(9),
        state: state.noteResolved && state.noteReceipts?.[path.slice(9)]?"VERIFIED":"UNKNOWN",
        dispatch_happened: true,
        result: {},
      });
    return route.fulfill({
      status: 404,
      json: { code: "CAPABILITY_UNAVAILABLE" },
    });
  });
  return state;
}
async function open(page: Page, hash = "home") {
  await page.goto(`/index.html?source=live#${hash}`);
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", SUBJECT);
}
async function go(page: Page, target: string, source = target) {
  const loaded = page.waitForResponse(
    (response) =>
      response.url().includes(`${API}views/${source}`) &&
      response.request().method() === "GET",
  );
  await page.evaluate((hash) => {
    location.hash = hash;
  }, target);
  await loaded;
  await expect(page.locator("main h1").first()).toBeVisible();
}
async function noHorizontalOverflow(page: Page) {
  expect(
    await page.evaluate(() => ({
      width: innerWidth,
      scroll: document.documentElement.scrollWidth,
    })),
  ).toEqual(expect.objectContaining({ width: expect.any(Number) }));
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBe(true);
}

test("SYNTHETIC HTTP: all V3 destinations reuse finite V2 views; responsive screenshots", async ({
  page,
}, info) => {
  const state = await installMock(page);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await open(page);
  await expect(page.getByRole("heading", { name: /把日常/ })).toBeVisible();
  await mkdir("docs/previews/v3", { recursive: true });
  for (const [target, source] of [
    ["home", "home"],
    ["room", "home"],
    ["memories", "memories"],
    ["models", "settings"],
    ["journal", "journal"],
    ["world", "world"],
    ["goals", "goals"],
    ["growth", "growth"],
    ["notifications", "journal"],
    ["devices", "devices"],
    ["backup", "runtime"],
    ["runtime", "runtime"],
    ["settings", "settings"],
    ["chat", "chat"],
  ]) {
    if (target !== "home") await go(page, target, source);
    await noHorizontalOverflow(page);
    await expect(page.locator("main")).not.toContainText(
      "把下一场流星雨留给我们",
    );
    if (
      [
        "home",
        "room",
        "memories",
        "models",
        "settings",
        "chat",
        "devices",
        "backup",
      ].includes(target)
    ) {
      await page.screenshot({
        path: `docs/previews/v3/${info.project.name}-${target}.png`,
        fullPage: true,
      });
    }
  }
  expect(state.views).not.toContain("models");
  expect(state.views).not.toContain("room");
  expect(state.views).not.toContain("backup");
  expect(state.requests.filter((x) => x.method !== "GET")).toEqual([]);
  expect(errors).toEqual([]);
});

test("SYNTHETIC HTTP: provider and memory drafts stay local; no fake write or paid test", async ({
  page,
}) => {
  const state = await installMock(page);
  await open(page, "models");
  await expect(page.locator(".v3-capability-card").first()).toContainText(
    "fixture-text",
  );
  await page.getByRole("button", { name: "添加供应商草稿" }).click();
  await page
    .getByRole("combobox", { name: "供应商预设", exact: true })
    .selectOption("deepseek");
  await page
    .getByLabel("已确认的 Base URL", { exact: true })
    .fill("https://fixture-provider.example/v1");
  await page.getByLabel("远端 Model ID", { exact: true }).fill("fixture-model");
  await page
    .getByLabel("模型别名（本地草稿）", { exact: true })
    .fill("SYNTHETIC local alias");
  await page.getByRole("button", { name: "整理配置草稿" }).click();
  await page.getByText("查看本地审阅草稿（不是应用成功回执）").click();
  await expect(page.locator(".v3-draft-result pre")).toContainText(
    "LOCAL_DRAFT_NOT_APPLIED",
  );
  await expect(
    page.getByRole("button", { name: /测试模型 · 需要后端支持/ }),
  ).toBeDisabled();
  await noHorizontalOverflow(page);
  await go(page, "memories");
  await expect(page.locator(".v3-memory-card")).toHaveCount(2);
  await page.getByLabel("搜索记忆", { exact: true }).fill("星图");
  await expect(page.locator(".v3-memory-card")).toHaveCount(1);
  await expect(page.locator(".v3-memory-card")).toContainText(MEMORY_B);
  await page.getByLabel("搜索记忆", { exact: true }).fill("");
  await page.getByLabel("选择记忆预览文件").setInputFiles({
    name: "synthetic-project-notes.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify([MEMORY_A, "SYNTHETIC newly supplied note"]),
    ),
  });
  await expect(page.locator(".v3-import-preview")).toContainText("1 条新草稿");
  await expect(page.locator(".v3-import-preview")).toContainText(
    "1 条文本重复",
  );
  await expect(
    page.getByRole("button", { name: "需要后端支持 · 暂不能提交" }).first(),
  ).toBeDisabled();
  await page.getByRole("button", { name: "写一条备注", exact: true }).click();
  await page
    .getByLabel("记忆草稿内容")
    .fill("SYNTHETIC user supplied draft, never lived experience");
  await expect(page.locator(".v3-note-draft")).toContainText("你提供的声明");
  await noHorizontalOverflow(page);
  await go(page, "models", "settings");
  await expect(page.locator(".v3-provider-editor")).toHaveCount(0);
  await go(page, "memories");
  await expect(page.locator(".v3-import-preview")).toHaveCount(0);
  await expect(page.locator(".v3-note-draft")).toHaveCount(0);
  expect(state.requests.filter((x) => x.method !== "GET")).toEqual([]);
});

test("SYNTHETIC HTTP: morning/midnight/system themes, reduced motion and navigation accessibility", async ({
  page,
}) => {
  await installMock(page);
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await open(page, "settings");
  await page.getByRole("button", { name: /跟随系统/ }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: /^晨雾 / }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: /^月光 / }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(
    page.getByRole("button", { name: "暂停自主调度" }),
  ).toBeEnabled();
  await go(page, "room", "home");
  expect(
    await page
      .locator(".v3-room-star")
      .first()
      .evaluate((el) => ({
        animation: getComputedStyle(el).animationName,
        transition: getComputedStyle(el).transitionDuration,
      })),
  ).toEqual({ animation: "none", transition: "0s" });
  if (
    await page
      .getByRole("button", { name: "打开更多导航", exact: true })
      .isVisible()
  ) {
    await page
      .getByRole("button", { name: "打开更多导航", exact: true })
      .click();
    await expect(page.locator(".v3-sidebar")).toHaveClass(/open/);
    await page.keyboard.press("Escape");
    await expect(page.locator(".v3-sidebar")).not.toHaveClass(/open/);
  }
  await noHorizontalOverflow(page);
});

test("SYNTHETIC HTTP failure: UNKNOWN uses GET original receipt, never second POST", async ({
  page,
}) => {
  const state = await installMock(page);
  state.abortMessage = true;
  let checks = 0;
  await page.route(`**${API}receipts/*`, route => {
    const id = state.messageBodies?.[0].client_request_id;
    expect(route.request().url().split('/').at(-1)).toBe(id);
    checks++;
    if (checks === 1) return route.abort('failed');
    return route.fulfill({status:200,json:envelope(state,{receipt_id:id,state:"UNKNOWN",dispatch_happened:true})});
  });
  await open(page, "chat");
  await page
    .getByLabel("输入消息")
    .fill("SYNTHETIC one-shot uncertain message");
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "核验这条回执" }),
  ).toBeVisible();
  await expect(page.locator(".live-turn")).not.toContainText(
    "SYNTHETIC one-shot uncertain message",
  );
  const draft = page.getByLabel("输入消息");
  await draft.fill("SYNTHETIC new unsent draft");
  const verify = page.getByRole("button", { name: "核验这条回执" });
  await verify.click();
  await expect(page.getByText("暂时无法核验这条回执，请在连接恢复后重试。", {exact:true})).toBeVisible();
  await expect(draft).toHaveValue("SYNTHETIC new unsent draft");
  await expect(page.getByRole("button", {name:"发送",exact:true})).toBeEnabled();
  await verify.click();
  await expect.poll(() => checks).toBe(2);
  await expect(page.locator(".live-reply")).toContainText("等待核验");
  await expect(page.locator(".live-reply")).toContainText("先核验原回执，不重复发送");
  expect(
    state.requests.filter((x) => x.method === "POST" && x.path === "messages"),
  ).toHaveLength(1);
  expect(
    state.requests.filter((x) => x.method === "POST" && x.path !== "messages"),
  ).toHaveLength(0);
});

for (const reply of ["", "SYNTHETIC original recovered reply"]) {
  test(`Daily chat: an original receipt resolves a lost response ${reply ? "with a reply" : "without a body"} and never resends`, async ({page}) => {
    const state = await installMock(page);
    state.abortMessage = true;
    const receiptReads: string[] = [];
    await page.route(`**${API}receipts/*`, route => {
      expect(route.request().method()).toBe("GET");
      const id = new URL(route.request().url()).pathname.split("/").at(-1)!;
      receiptReads.push(id);
      return route.fulfill({json: envelope(state, {
        receipt_id: id, operation: "MESSAGE", state: "VERIFIED", dispatch_happened: true,
        result: reply ? {text: reply} : {},
      })});
    });

    await open(page, "chat");
    await page.setViewportSize({width: 390, height: 480});
    const draft = page.getByLabel("输入消息", {exact: true});
    const submitted = "SYNTHETIC request whose response was lost";
    const unsent = "SYNTHETIC new draft during verification";
    await draft.fill(submitted);
    await page.getByRole("button", {name: "发送", exact: true}).click();
    const turn = page.locator(".live-turn");
    await expect(turn).toContainText("等待核验");
    await expect(turn).not.toContainText(submitted);
    await draft.fill(unsent);
    await turn.getByRole("button", {name: "核验这条回执"}).click();

    if (reply) {
      await expect(turn.getByText(reply, {exact: true})).toHaveCount(1);
      await expect(turn).toContainText("已收到");
      const refreshed = page.waitForResponse(response =>
        new URL(response.url()).pathname === `${API}views/chat` && response.request().method() === "GET");
      await page.getByRole("button", {name: "刷新真实状态", exact: true}).click();
      await refreshed;
      await expect(turn.getByText(reply, {exact: true})).toHaveCount(1);
    } else {
      await expect(turn).toContainText("原回执已核验，当前没有可恢复的回复。");
      await expect(turn).toContainText("已核验 · 无正文");
    }
    await expect(turn).toHaveCount(1);
    await expect(turn).not.toContainText(/等待核验|这次未提交/);
    await expect(turn.getByRole("button", {name: "核验这条回执"})).toHaveCount(0);
    await expect(draft).toHaveValue(unsent);
    expect(receiptReads).toEqual([state.messageBodies?.[0].client_request_id]);
    expect(state.requests.filter(request => request.method === "POST")).toEqual([
      {method: "POST", path: "messages"},
    ]);
    expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain(submitted);
  });
}

test("SYNTHETIC chat keeps keyboard focus when the first view finishes loading", async ({page}) => {
  const state = await installMock(page);
  let pending: Route | undefined;
  await page.route(`**${API}views/chat`, route => { pending = route; }, {times:1});
  await open(page, "chat");
  await expect.poll(() => Boolean(pending)).toBe(true);
  const draft = page.getByLabel("输入消息");
  await draft.focus();
  await draft.fill("SYNTHETIC draft before the first projection");
  const send = page.getByRole("button", {name:"发送",exact:true});
  await expect(send).toBeDisabled();
  await pending!.fulfill({status:200,json:envelope(state,viewData(state,"chat"))});
  await expect(send).toBeEnabled();
  await expect(draft).toBeFocused();
  await expect(draft).toHaveValue("SYNTHETIC draft before the first projection");
});

test("SYNTHETIC chat receipt cannot reappear after a newer privacy watermark", async ({page}) => {
  const state = await installMock(page);
  let pending: Route | undefined;
  state.abortMessage = true;
  await page.route(`**${API}receipts/*`, route => { pending = route; });
  await open(page, "chat");
  await page.getByLabel("输入消息").fill("SYNTHETIC pending before source withdrawal");
  await page.getByRole("button", {name:"发送",exact:true}).click();
  await page.getByRole("button", {name:"核验这条回执"}).click();
  await expect.poll(() => Boolean(pending)).toBe(true);
  state.watermark = "fixture-privacy-after-receipt";
  await page.getByRole("button", {name:"刷新真实状态",exact:true}).click();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  await pending!.abort("failed");
  await expect(page.getByRole("button", {name:"核验这条回执"})).toHaveCount(0);
  await expect(page.locator(".live-turn")).toHaveCount(0);
});

test("SYNTHETIC lifecycle: privacy/run update clears bodies; late reply cannot revive; logout clears ephemeral state", async ({
  page,
}) => {
  const state = await installMock(page);
  await open(page, "chat");
  await page
    .getByLabel("输入消息")
    .fill("SYNTHETIC first disposable message");
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect(page.locator(".live-reply")).toContainText(PRIVATE_MARKER);
  await expect(page.locator(".live-reply pre code")).toContainText(
    "const status",
  );
  state.watermark = "fixture-privacy-2";
  state.revision++;
  await page.getByRole("button", { name: "刷新真实状态" }).click();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  state.delayMessage = true;
  await page
    .getByLabel("输入消息")
    .fill("SYNTHETIC pending disposable message");
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect.poll(() => Boolean(state.messageRoute)).toBe(true);
  const oldEnvelope = envelope(state, {
    receipt_id: "fixture-stale",
    state: "VERIFIED",
    dispatch_happened: true,
    result: { text: PRIVATE_MARKER },
  });
  state.watermark = "fixture-privacy-3";
  state.run = "c".repeat(32);
  state.revision++;
  await page.getByRole("button", { name: "刷新真实状态" }).click();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  await state.messageRoute!.fulfill({ status: 200, json: oldEnvelope });
  await expect(page.locator(".live-turn")).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText(PRIVATE_MARKER);
  await page
    .getByRole("button", { name: "退出并清除本机视图", exact: true })
    .click();
  await expect(page.getByLabel("Subject ID", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([
    "nana-space.preferences.v1",
  ]);
  expect(
    await page.evaluate(() => JSON.stringify(Object.entries(localStorage))),
  ).not.toMatch(
    /SYNTHETIC_EPHEMERAL_BODY|SYNTHETIC pending|csrf|refresh|password|api_key|token/i,
  );
  await page.reload();
  await expect(page.getByLabel("Subject ID", { exact: true })).toBeVisible();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  expect(
    state.requests.filter((x) => x.method === "POST" && x.path === "messages"),
  ).toHaveLength(2);
});

test("SYNTHETIC race: delayed previous-page projection cannot appear on new destination", async ({
  page,
}) => {
  const state = await installMock(page);
  await open(page);
  state.delayMemories = true;
  await page.evaluate(() => {
    location.hash = "memories";
  });
  await expect.poll(() => Boolean(state.memoryRoute)).toBe(true);
  await go(page, "models", "settings");
  await expect(page.locator(".v3-model-center")).toBeVisible();
  await state.memoryRoute!.fulfill({
    status: 200,
    json: envelope(state, viewData(state, "memories")),
  });
  await expect(page.locator(".v3-model-center")).toBeVisible();
  await expect(page.locator(".v3-memory-card")).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText(MEMORY_A);
  await expect(page.locator(".v3-capability-card").first()).toContainText(
    "fixture-text",
  );
  expect(state.requests.filter((x) => x.method !== "GET")).toEqual([]);
});

test("SYNTHETIC pairing race: late one-time offer stays cleared after leaving devices", async ({
  page,
}) => {
  const state = await installMock(page);
  state.delayPair = true;
  await open(page, "devices");
  await page
    .getByRole("button", { name: "生成最小权限一次性配对码", exact: true })
    .click();
  await expect.poll(() => Boolean(state.pairRoute)).toBe(true);
  await go(page, "models", "settings");
  await state.pairRoute!.fulfill({
    status: 200,
    json: envelope(state, {
      pairing_code: "TEST_ONLY_NOT_SECRET_ONE_TIME_PAIR_CODE_1234567890",
    }),
  });
  await go(page, "devices");
  await expect(page.locator(".live-pair-code")).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText(
    "TEST_ONLY_NOT_SECRET_ONE_TIME_PAIR_CODE",
  );
  expect(
    state.requests.filter(
      (x) => x.path === "devices/offers" && x.method === "POST",
    ),
  ).toHaveLength(1);
});

test("SYNTHETIC host race: logout while confirmation is pending prevents operation dispatch", async ({
  page,
}) => {
  const state = await installMock(page);
  state.delayConfirmation = true;
  await open(page, "backup");
  page.on("dialog", (dialog) => dialog.accept());
  await page
    .getByRole("button", { name: "请求 Core 一致性备份", exact: true })
    .click();
  await expect.poll(() => Boolean(state.confirmationRoute)).toBe(true);
  await page
    .getByRole("button", { name: "退出并清除本机视图", exact: true })
    .click();
  await expect(page.getByLabel("Subject ID", { exact: true })).toBeVisible();
  await state.confirmationRoute!.fulfill({
    status: 200,
    json: envelope(state, {
      confirmation_id: "TEST_ONLY_NOT_SECRET_CONFIRMATION_1234567890",
    }),
  });
  await expect(page.locator(".live-receipt")).toHaveCount(0);
  expect(
    state.requests.filter(
      (x) => x.path === "host/confirmations" && x.method === "POST",
    ),
  ).toHaveLength(1);
  expect(
    state.requests.filter((x) => x.path === "host/operations"),
  ).toHaveLength(0);
  expect(
    await page.evaluate(() => JSON.stringify(Object.entries(localStorage))),
  ).not.toContain("TEST_ONLY_NOT_SECRET_CONFIRMATION");
});

test("SYNTHETIC browser-only: 120 percent type, route history and native-back event preserve layout", async ({
  page,
}) => {
  const state = await installMock(page);
  await open(page);
  await go(page, "settings");
  const originalSize = await page
    .locator(".v3-page-heading h1")
    .evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
  await page
    .getByRole("combobox", { name: "文字大小", exact: true })
    .selectOption("1.2");
  await expect
    .poll(async () =>
      page
        .locator(".v3-page-heading h1")
        .evaluate((el) => parseFloat(getComputedStyle(el).fontSize)),
    )
    .toBeCloseTo(originalSize * 1.2, 1);
  await noHorizontalOverflow(page);
  for (const [target, source] of [
    ["models", "settings"],
    ["memories", "memories"],
    ["chat", "chat"],
    ["home", "home"],
  ]) {
    await go(page, target, source);
    await noHorizontalOverflow(page);
  }
  await go(page, "room", "home");
  await expect(page.locator(".v3-room-page")).toBeVisible();
  const returned = page.waitForResponse(
    (response) =>
      response.url().includes(`${API}views/home`) &&
      response.request().method() === "GET",
  );
  await page.goBack();
  await returned;
  await expect(page).toHaveURL(/#home$/);
  await expect(page.locator(".v3-room-page")).toHaveCount(0);
  const more = page.getByRole("button", { name: "打开更多导航", exact: true });
  if (await more.isVisible()) {
    await more.click();
    await expect(page.locator(".v3-sidebar")).toHaveClass(/open/);
    // This validates the Web listener only, not physical Android back delivery.
    await page.evaluate(() =>
      window.dispatchEvent(new Event("nana-android-back")),
    );
    await expect(page.locator(".v3-sidebar")).not.toHaveClass(/open/);
    await expect(page).toHaveURL(/#home$/);
  }
  await noHorizontalOverflow(page);
  expect(state.requests.filter((x) => x.method !== "GET")).toEqual([]);
});

test("Mobile history Back keeps the chat draft and clears the models page notice", async ({page}) => {
  const state = await installMock(page);
  await page.setViewportSize({width: 390, height: 480});
  await open(page, "chat");
  const draft = "SYNTHETIC 聊天里还没有发的草稿";
  const composer = page.getByLabel("输入消息", {exact: true});
  await composer.fill(draft);

  await page.getByRole("button", {name: "打开导航", exact: true}).click();
  await page.getByRole("button", {name: "模型中心", exact: true}).click();
  await page.getByRole("button", {name: "添加供应商草稿", exact: true}).click();
  await page.getByRole("combobox", {name: "供应商预设", exact: true}).selectOption("deepseek");
  await page.getByLabel("已确认的 Base URL", {exact: true}).fill("https://fixture-provider.example/v1");
  await page.getByLabel("远端 Model ID", {exact: true}).fill("fixture-model");
  await page.getByLabel("模型别名（本地草稿）", {exact: true}).fill("SYNTHETIC alias");
  await page.getByRole("button", {name: "整理配置草稿", exact: true}).click();
  const modelNotice = page.getByRole("status").filter({hasText: "配置草稿已整理"});
  await expect(modelNotice).toBeVisible();

  // Exercise Web history traversal, independent of Android's native dispatch.
  await page.goBack();
  await expect(page).toHaveURL(/#chat$/);
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", SUBJECT);
  await expect(composer).toHaveValue(draft);
  const composerCovered = await composer.evaluate(element => {
    const rect = element.getBoundingClientRect();
    return Boolean(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)?.closest(".v3-toast"));
  });
  expect(composerCovered, "the previous page notice covers the composer").toBe(false);
  await expect(modelNotice).toHaveCount(0, {timeout: 1200});
  await composer.click();
  await composer.press("End");
  await page.keyboard.insertText("，可以继续编辑");
  await expect(composer).toHaveValue(draft + "，可以继续编辑");
  expect(state.requests.filter(({method}) => method !== "GET")).toHaveLength(0);
});

test("SYNTHETIC living recovery: retained exchanges reopen and only original body-free pending receipts can be verified", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {conversation_history: true};
  state.history = {items: [{exchange_record_id: "exchange-retained", message_id: "source-reference-not-request-uuid",
    user_text: "SYNTHETIC retained user wording", reply_text: "SYNTHETIC retained sourced reply", created_at_us: 1793026800000000}],
    pending_receipts: [{receipt_id: "original-request-uuid", state: "REQUESTED", text: "NEVER_RESTORE_UNCERTAIN_BODY"}]};
  await open(page, "chat");
  await expect(page.locator(".live-turn")).toHaveCount(2);
  await expect(page.locator(".live-reply").first()).toContainText("retained sourced reply");
  await expect(page.locator("main")).not.toContainText("NEVER_RESTORE_UNCERTAIN_BODY");
  await page.getByRole("button", {name: "核验这条回执"}).click();
  await expect.poll(() => state.requests.filter(x => x.path === "receipts/original-request-uuid").length).toBe(1);
  expect(state.requests.filter(x => x.path.includes("source-reference-not-request-uuid"))).toEqual([]);
  await page.reload();
  await expect(page.locator(".live-turn")).toHaveCount(2);
  await expect(page.locator(".live-reply").first()).toContainText("retained sourced reply");
  state.history = {items: [], pending_receipts: []};
  state.watermark = "fixture-withdrawn";
  await page.getByRole("button", {name: "刷新真实状态"}).click();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  expect(state.requests.filter(x => x.method !== "GET")).toEqual([]);
  expect(await page.evaluate(() => JSON.stringify(Object.entries(localStorage)))).not.toContain("retained user wording");
});

test("SYNTHETIC living privacy: a withdrawal between view and history clears transient bodies and drafts", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {conversation_history: true};
  state.history = {items: [], pending_receipts: []};
  await open(page, "chat");
  await page.getByLabel("输入消息").fill("SYNTHETIC current transient wording");
  await page.getByRole("button", {name: "发送", exact: true}).click();
  await expect(page.locator(".live-reply")).toContainText(PRIVATE_MARKER);
  await page.getByLabel("输入消息").fill("SYNTHETIC unfinished draft");
  state.historyWatermark = "fixture-history-newer-than-view";
  await page.getByRole("button", {name: "刷新真实状态"}).click();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  await expect(page.getByLabel("输入消息")).toHaveValue("");
  expect(state.requests.filter(x => x.method === "POST" && x.path === "messages")).toHaveLength(1);
});

test("SYNTHETIC living boundaries: reader history stays gated, Bili coverage is honest, web vault remains read-only", async ({page}) => {
  const state = await installMock(page);
  state.roles = ["READER", "HOST_ADMIN"];
  state.capabilities = {conversation_history: true, platform_bilibili_history: true, durable_provider_binding: true, native_secret_binding: true};
  state.biliHistory = {items: [{source_memory_id: "source-public-video", bvid: "BV1t55v6DE2v", title: "SYNTHETIC public source video",
    coverage: "METADATA_ONLY_NOT_WATCHED", observed_at_us: 1793026800000000, comment_samples: 2, visual_frames: 0, source_origin: "REAL_PLATFORM_HTTP", watched: true}]};
  await open(page, "chat");
  await expect(page.getByLabel("输入消息")).toBeDisabled();
  expect(state.requests.filter(x => x.path === "conversation/history")).toEqual([]);
  await go(page, "bilibili", "world");
  await expect(page.locator(".v4-bili-card")).toContainText("只读到视频信息");
  await expect(page.locator(".v4-bili-card")).toContainText("尚无可确认的语义理解记录");
  await expect(page.getByRole("link", {name: "在B站打开"})).toHaveAttribute("href", "https://www.bilibili.com/video/BV1t55v6DE2v");
  await noHorizontalOverflow(page);
  await go(page, "models", "settings");
  await expect(page.getByLabel("安全凭据绑定")).toContainText("宿主加密保险库 · revision 7");
  await expect(page.getByRole("button", {name: /绑定 .* 凭据|轮换 .* 凭据|撤销 .* 凭据/})).toHaveCount(0);
  expect(state.requests.filter(x => x.method !== "GET")).toEqual([]);
});

test("SYNTHETIC shared presence: original candidates appear in room without being delivered or notified", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {shared_life_candidates: true};
  state.shares = {coverage: "ORIGINAL_C_APPROVED_CANDIDATES_ONLY", external_delivery: false,
    items: [{candidate_record_id: "candidate-real-core", cycle_id: "cycle-original-c", topic: "experience.sourced", state: "DEFER_BUSY", delivery: "NONE",
      source_record_ids: ["record-source"], source_memory_ids: ["memory-source"], text: "UNSUPPORTED_NARRATIVE_MUST_NOT_RENDER"}]};
  await open(page, "room");
  const card = page.locator(".v3-card").filter({has: page.getByRole("heading", {name: "留待分享的片刻"})});
  await expect(card).toContainText("尚未送达");
  await expect(card).toContainText("知道你正忙，先留在这里");
  await expect(card).not.toContainText("UNSUPPORTED_NARRATIVE_MUST_NOT_RENDER");
  await noHorizontalOverflow(page);
  state.shares = {...state.shares, items: []};
  state.watermark = "fixture-shared-source-withdrawn";
  await page.getByRole("button", {name: "刷新真实状态"}).click();
  await expect(card).toHaveCount(0);
  expect(state.requests.filter(x => x.method !== "GET")).toEqual([]);
});

test("Shared-life mobile card explains delivery limits without mistaking eligibility for delivery", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {shared_life_candidates: true};
  const item = {
    candidate_record_id: "candidate-current", cycle_id: "cycle-origin", state: "DENY_PRIVACY", delivery: "NONE",
    source_record_ids: ["project-record"], source_memory_ids: ["project-memory"],
  };
  state.shares = {coverage: "ORIGINAL_C_APPROVED_CANDIDATES_ONLY", external_delivery: false, items: [item]};
  await open(page, "room");
  const card = page.locator(".v3-card").filter({has: page.getByRole("heading", {name: "留待分享的片刻"})});
  await expect(card).toContainText("尚未送达");
  await expect(card).toContainText("当前投递范围不允许这条分享", {timeout: 1600});

  const refresh = page.getByRole("button", {name: "刷新真实状态", exact: true});
  state.shares = {...state.shares, items: [{...item, state: "ELIGIBLE"}]};
  await refresh.click();
  await expect(card).toContainText("当前接收条件已满足");
  await expect(card).toContainText("尚未送达");
  await noHorizontalOverflow(page);

  state.shares = {...state.shares, items: []};
  state.watermark = "fixture-share-scope-reduced";
  await refresh.click();
  await expect(card).toHaveCount(0);
  expect(state.requests.filter(request => request.method !== "GET")).toHaveLength(0);
});

test("SYNTHETIC inner state: sourced concerns use plain Chinese, withdrawal removes them", async ({page}) => {
  const state=await installMock(page);
  state.lifeItems=[
    {section:"affect",category:"SOCIAL_APPETITE",state:"QUIET",reference:"fixture:appetite"},
    {section:"concerns",category:"OPEN_CONCERN",state:"TRANSIENT",reference:"fixture:curiosity",as_of_us:1793026800000000},
  ];
  await open(page,"room");
  await expect(page.locator("main")).toContainText("这会儿想安静一会儿");
  const thought=page.locator(".v3-record").filter({hasText:"心里惦记着的事"});
  await expect(thought).toContainText("刚浮现的念头");
  await expect(thought.locator("summary")).toHaveText(/查看来源/);
  await thought.locator("summary").click();
  await expect(thought).toContainText("fixture:curiosity");
  await expect(thought).toContainText("OPEN_CONCERN");
  await noHorizontalOverflow(page);
  state.lifeItems=[]; state.watermark="fixture-concern-withdrawn";
  await page.getByRole("button",{name:"刷新真实状态"}).click();
  await expect(thought).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText("这会儿想安静一会儿");
  expect(state.requests.filter(x=>x.method!=="GET")).toEqual([]);
});

test("Sharing notification inbox opens the authorized life view and withholds changed sources", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {notification_inbox: true};
  let inboxReads = 0;
  let sourcesChanged = false;
  await page.route(`**${API}notifications/inbox`, route => {
    inboxReads++;
    expect(route.request().method()).toBe("GET");
    const item = {event_id:"share.fixture", page:"home", kind:"SHARED_CANDIDATE_AVAILABLE"};
    return route.fulfill({status:200, json:envelope(state, {
      privacy_watermark:state.watermark,
      state:sourcesChanged ? "SOURCE_CHANGED_REFRESH_REQUIRED" : "SUBSCRIPTION_HINTS_NOT_SOCIAL_DELIVERY",
      ...(sourcesChanged ? {} : {private_body_in_notification:false}),
      items:sourcesChanged ? [] : [item],
    })});
  });
  await open(page, "home");
  const bell = page.getByRole("button", {name:"打开通知信箱", exact:true});
  await bell.click();
  await expect(page.getByRole("status").filter({hasText:"有 1 条分享提示"})).toBeVisible();
  await expect(page.getByText("原始分类：journal", {exact:false})).toHaveCount(0);
  expect(inboxReads).toBe(1);
  const openLife = page.getByRole("button", {name:"查看生活空间", exact:true});
  await openLife.click();
  await expect(page).toHaveURL(/#home$/);

  sourcesChanged = true;
  await bell.click();
  await expect(page.getByRole("status").filter({hasText:"通知来源已变化"})).toBeVisible();
  await expect(openLife).toHaveCount(0);
  expect(inboxReads).toBe(2);

  state.roles = ["READER"];
  await page.getByRole("button", {name:"刷新真实状态", exact:true}).click();
  await expect(page.getByRole("status").filter({hasText:"当前会话无法读取通知信箱"})).toBeVisible();
  expect(inboxReads).toBe(2);
  await go(page, "runtime");
  const maintenance = page.getByText("此 Space 未配置独立维护入口。", {exact:false});
  await expect(maintenance).toBeVisible();
  await expect(maintenance.getByRole("link")).toHaveCount(0);
  expect(state.requests.filter(r => r.method !== "GET")).toEqual([]);
  await noHorizontalOverflow(page);
});

test("Android foreground inbox uses the paired bridge and fails closed on older builds", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {notification_inbox: true};
  let bridgeReads = 0;
  let legacyBridge = false;
  await page.route("**/synthetic-native-inbox", route => {
    bridgeReads++;
    expect(route.request().method()).toBe("GET");
    if (legacyBridge) return route.fulfill({status:403, json:{code:"NATIVE_OPERATION_DENIED"}});
    return route.fulfill({status:200, json:envelope(state, {
      state:"SUBSCRIPTION_HINTS_NOT_SOCIAL_DELIVERY", private_body_in_notification:false,
      privacy_watermark:state.watermark,
      items:[{event_id:"native.share.fixture", kind:"SHARED_CANDIDATE_AVAILABLE", page:"home"}],
    })});
  });
  await page.addInitScript(({subject, api}) => {
    const w = window as unknown as Record<string, unknown>;
    w.androidBridge = {};
    w.Capacitor = {
      PluginHeaders:[{name:"NanaHost", methods:["status","launchRoute","call"].map(name => ({name,rtype:"promise"}))}],
      async nativePromise(_plugin: string, method: string, options: {operation:string; data:Record<string, string>}) {
        if (method === "status") return {paired:true, subject_id:subject};
        if (method === "launchRoute") return {page:"notifications"};
        const op = options.operation;
        const path = op === "bootstrap" ? api + "bootstrap"
          : op === "view" ? api + "views/" + options.data.page
          : op === "notifications.inbox" && !Object.keys(options.data).length ? "/synthetic-native-inbox"
          : "";
        if (!path) throw new Error("NATIVE_OPERATION_DENIED");
        const response = await fetch(path);
        const answer = await response.json();
        if (!response.ok) throw new Error(answer.code);
        return answer;
      },
    };
  }, {subject:SUBJECT, api:API});
  await open(page, "notifications");
  const status = page.getByRole("status").filter({hasText:"分享提示"});
  await expect(status).toContainText("有 1 条分享提示");
  await expect(page.getByRole("button", {name:"查看生活空间",exact:true})).toBeVisible();
  await expect.poll(() => bridgeReads).toBeGreaterThan(0);

  legacyBridge = true;
  await page.getByRole("button", {name:"刷新真实状态",exact:true}).click();
  await expect(page.getByRole("status").filter({hasText:"通知信箱状态未知"})).toBeVisible();
  await expect(page.getByRole("button", {name:"查看生活空间",exact:true})).toHaveCount(0);
  expect(state.requests.some(r => r.path === "notifications/inbox")).toBe(false);
  expect(state.requests.filter(r => r.method !== "GET")).toEqual([]);
});

test("Next Experience: authorized console reads and filters original projections", async ({ page }) => {
  const state = await installMock(page);
  await open(page);
  await go(page, "runtime", "runtime");
  await page.getByRole("button", { name: "读取最新数据" }).click();
  const panel = page.locator(".next-console");
  await expect(panel).toContainText("来源时间");
  await panel.getByLabel("筛选字段或内容").fill("no-such-field-marker");
  await expect(panel.locator("details")).toHaveCount(0);
  await panel.getByLabel("筛选字段或内容").fill("");
  await panel.getByLabel("数据范围").selectOption("memories");
  await expect(panel).toContainText("来源时间");
  await panel.locator("summary", {hasText: /^memories$/}).click();
  await expect(panel).toContainText(MEMORY_A);
  expect(state.requests.filter(r => r.method === "POST")).toHaveLength(0);
});

test("Operation lookup verifies an exact receipt without rendering a private result", async ({page}) => {
  const state = await installMock(page);
  const checked: string[] = [];
  await page.route(`**${API}receipts/*`, route => {
    const id = new URL(route.request().url()).pathname.split("/").at(-1)!;
    checked.push(id);
    expect(route.request().method()).toBe("GET");
    if (id === "unauthorized.fixture") return route.fulfill({status:404,json:{code:"RECEIPT_NOT_FOUND"}});
    return route.fulfill({status:200,json:envelope(state,{
      receipt_id:id === "wrong.fixture" ? "foreign.fixture" : id, state:"UNKNOWN",
      dispatch_happened:true, result:{text:PRIVATE_MARKER},
    })});
  });
  await open(page, "runtime");
  const lookup = page.getByRole("region", {name:"按编号核验操作",exact:true});
  const field = lookup.getByRole("textbox", {name:"原请求编号",exact:true});
  const check = lookup.getByRole("button", {name:"核验原请求",exact:true});
  await field.fill("previous.fixture");
  await check.click();
  await expect(lookup.getByRole("status")).toContainText("待核验");
  await expect(lookup.getByRole("status")).toContainText("已派发");
  await expect(lookup).not.toContainText(PRIVATE_MARKER);
  await field.fill("wrong.fixture");
  await check.click();
  await expect(lookup.getByRole("status")).toContainText("未返回可核验的回执");
  await field.fill("unauthorized.fixture");
  await check.click();
  await expect(lookup.getByRole("status")).toContainText("未能核验此编号");
  expect(checked).toEqual(["previous.fixture","wrong.fixture","unauthorized.fixture"]);
  expect(state.requests.filter(request => request.method === "POST")).toHaveLength(0);
  await page.reload();
  await expect(field).toHaveValue("");
  await noHorizontalOverflow(page);
});

test("SYNTHETIC host receipt recovery is scoped to the current authorized session", async ({page}) => {
  const state = await installMock(page);
  const key = "nana-space.host-attempt.v1";
  const id = "02ebd399-5720-4682-8de4-1c12e33a9fa1";
  const scope = (generation: number) => JSON.stringify(["OWNED_DEVELOPMENT_ONLY", SUBJECT, "a".repeat(64), generation]);
  await open(page, "runtime");
  const pending = page.getByRole("region", {name:"待核验宿主操作", exact:true});

  const seed = (generation: number) => page.evaluate(({key, id, binding}) => {
    sessionStorage.setItem(key, JSON.stringify({scope:binding, attempts:[{id,operation:"RESTART"}]}));
  }, {key, id, binding:scope(generation)});
  await seed(0);
  await page.reload();
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", SUBJECT);
  await expect(pending).toHaveCount(0);
  await expect.poll(() => page.evaluate(key => sessionStorage.getItem(key), key)).toBeNull();

  await seed(1);
  await page.reload();
  await expect(pending).toContainText(id);
  state.roles = ["READER"];
  await page.reload();
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", SUBJECT);
  await expect(pending).toHaveCount(0);
  await expect.poll(() => page.evaluate(key => sessionStorage.getItem(key), key)).toBeNull();
  expect(state.requests.filter(request => request.path.startsWith("receipts/") || request.path === "host/operations")).toHaveLength(0);
});

test("Growth brings current learning methods above other records and distinguishes missing data", async ({page}) => {
  const state = await installMock(page);
  const relatedRecords = Array.from({length: 12}, (_, index) => ({
    section: "skills", category: "CODE_SKILL", state: "ACTIVE", reference: `skill-${index}`,
  }));
  const learning = [
    {section: "learning", category: "METHOD_LESSON", state: "CANDIDATE", reference: "new-candidate"},
    {section: "learning", category: "METHOD_LESSON", state: "TESTED", reference: "tested-method"},
    {section: "learning", category: "METHOD_LESSON", state: "ACTIVE", reference: "enabled-method"},
  ];
  let coverage = "CURRENT";
  let items = [...relatedRecords, ...learning];
  await page.route(`**${API}views/growth`, route => route.fulfill({status: 200, json: {
    ...envelope(state, {...viewData(state, "growth"), items}), coverage,
  }}));
  await open(page, "growth");

  const methods = page.locator("section.v3-card").filter({
    has: page.getByRole("heading", {name: "近期学习方法", exact: true}),
  });
  await expect(methods).toBeVisible({timeout: 3000});
  const rows = methods.getByRole("article");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("候选 · 待验证");
  await expect(rows.nth(1)).toContainText("测试通过 · 待启用");
  await expect(rows.nth(2)).toContainText("已启用");
  await rows.nth(0).getByText("查看来源").click();
  await expect(rows.nth(0).getByText("new-candidate", {exact: true})).toBeVisible();
  await noHorizontalOverflow(page);

  const refresh = page.getByRole("button", {name: "刷新真实状态", exact: true});
  coverage = "STALE";
  await refresh.click();
  await expect(methods).toContainText("学习记录有待刷新");
  await expect(page.getByText("new-candidate", {exact: true})).toHaveCount(0);

  coverage = "CURRENT";
  items = relatedRecords;
  await refresh.click();
  await expect(methods).toContainText("当前可见范围暂无学习方法记录");
  await expect(page.getByText("已有的能力").first()).toBeVisible();

  coverage = "NO_DATA";
  items = [];
  await refresh.click();
  await expect(methods).toContainText("当前可见范围暂无学习方法记录");
  await expect(page.getByText("已有的能力")).toHaveCount(0);
  expect(state.requests.filter(request => request.method !== "GET")).toHaveLength(0);
});

test("Growth distinguishes skill review from verified execution outcomes", async ({page}) => {
  const state = await installMock(page);
  let unavailable = false;
  await page.route(`**${API}views/growth`, route => route.fulfill({status:200, json:{
    ...envelope(state, {...viewData(state, "growth"), skill_versions:[
      {record_id:"skill-review", name:"document-outline", revision:2, state:"ACTIVE", passed_cases:3, test_cases:3,
        verified_success_action_id:"verified-success-example"},
      {record_id:"skill-paused", name:"earlier-outline", revision:1, state:"SUSPENDED",
        passed_cases:2, test_cases:2, verified_mismatch_action_id:"verified-action-example"},
    ]}), coverage:unavailable?"STALE":"CURRENT",
  }}));
  await open(page, "growth");
  const skills = page.getByRole("region", {name:"技能状态", exact:true});
  await expect(skills).toContainText("document-outline · v2");
  await expect(skills).toContainText("已审核 · 当前运行资格待宿主确认");
  await expect(skills).toContainText("已记录测试通过 3/3");
  await expect(skills).toContainText("实际调用已核验，结果通过独立验证");
  await expect(skills).toContainText("verified-success-example");
  await expect(skills).toContainText("已暂停");
  await expect(skills).toContainText("实际调用已核验，结果未达到预期");
  await expect(skills).toContainText("verified-action-example");
  unavailable = true;
  await page.getByRole("button", {name:"刷新真实状态", exact:true}).click();
  await expect(skills).toHaveCount(0);
  await expect(page.getByText("verified-action-example")).toHaveCount(0);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC web login connects without persisting the password", async ({page}) => {
  const state=await installMock(page);state.loggedIn=false;
  let logins=0;
  await page.route(`**${API}session`,async route=>{
    if(route.request().method()!=='POST')return route.fallback();
    const request=route.request().postDataJSON();
    expect(request.subject_id).toBe(SUBJECT);
    expect(request.password).toBe('synthetic-login-password');
    logins++;state.loggedIn=true;
    return route.fulfill({status:200,json:envelope(state,{csrf:'TEST_ONLY_NOT_SECRET_CSRF_BOUNDARY_00000000'})});
  });
  await page.goto('/index.html?source=live#home');
  await page.getByLabel('Subject ID',{exact:true}).fill(SUBJECT);
  await page.getByLabel('会话口令',{exact:true}).fill('synthetic-login-password');
  await page.getByRole('button',{name:'安全连接',exact:true}).click();
  await expect(page.locator('main')).toHaveAttribute('data-subject-id',SUBJECT);
  expect(logins).toBe(1);
  expect(await page.evaluate(()=>JSON.stringify(localStorage))).not.toContain('synthetic-login-password');
  await noHorizontalOverflow(page);
});

test("SYNTHETIC model setup draft is discarded at logout and re-login", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {provider_configuration_write: true};
  let logins = 0;
  await page.route(`**${API}session`, (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    logins++;
    state.loggedIn = true;
    return route.fulfill({status: 200, json: envelope(state, {
      csrf: "TEST_ONLY_NOT_SECRET_CSRF_BOUNDARY_00000000",
    })});
  });
  await open(page, "models");
  const wizard = page.getByRole("region", {name: "模型配置向导"});
  const model = wizard.getByLabel("模型名称", {exact: true});
  const savedRoute = page.getByRole("region", {name: "对话模型运行状态"});
  await expect(savedRoute).toContainText("已保存的默认模型：fixture-text");
  await expect(model).toBeEnabled();
  const initialModel = await model.inputValue();
  await wizard.getByRole("combobox", {name: "服务商", exact: true}).selectOption("compatible");
  const address = wizard.getByLabel("API 地址", {exact: true});
  await address.fill("https://unsaved-fixture.example/v1");
  await model.fill("fixture.unsaved");
  await go(page, "chat");
  await go(page, "models", "settings");
  await expect(model).toHaveValue("fixture.unsaved");
  await expect(address).toHaveValue("https://unsaved-fixture.example/v1");

  await page.getByRole("button", {name: "退出并清除本机视图", exact: true}).click();
  await expect(wizard).toHaveCount(0);
  const subject = page.getByLabel("Subject ID", {exact: true});
  await subject.fill(SUBJECT);
  await page.getByLabel("会话口令", {exact: true}).fill("synthetic-login-password");
  await page.getByRole("button", {name: "安全连接", exact: true}).click();
  await expect(savedRoute).toContainText("已保存的默认模型：fixture-text");
  await expect(wizard.getByRole("combobox", {name: "服务商", exact: true})).toHaveValue("deepseek");
  await expect(model).toHaveValue(initialModel);
  await expect(address).not.toHaveValue("https://unsaved-fixture.example/v1");
  await expect(wizard.getByRole("status")).toBeHidden();
  expect(logins).toBe(1);
  expect(state.requests.filter(({method}) => method !== "GET")).toEqual([
    {method: "DELETE", path: "session"},
  ]);
  await noHorizontalOverflow(page);
});

test("Product navigation searches across the three spaces and opens the existing model center", async ({page}) => {
  await installMock(page);
  await open(page);
  if (page.viewportSize()!.width < 700) await page.getByRole("button", {name:"打开导航"}).click();
  const nav = page.getByRole("navigation", {name:"产品空间"});
  for (const title of ["共同生活空间", "专业控制中心", "奈奈自主工作台"]) {
    await expect(nav.getByText(title, {exact:true})).toBeVisible();
  }
  const search = page.getByRole("searchbox", {name:"查找功能"});
  await search.fill("没有这个功能");
  await expect(nav.getByRole("status")).toHaveText("没有匹配的功能");
  await search.fill("API KEY");
  await expect(nav.getByRole("button")).toHaveCount(1);
  await nav.getByRole("button", {name:"模型中心"}).click();
  await expect(page).toHaveURL(/#models$/);
  await expect(page.locator("main h1")).toContainText("模型中心");
  await noHorizontalOverflow(page);
});

test("Daily chat: message area owns the screen and options remain reachable", async ({page}) => {
  await installMock(page); await open(page); await go(page, "chat", "chat");
  const log = page.getByRole("log", {name:"当前会话"});
  const box = await log.boundingBox();
  expect(box!.height).toBeGreaterThan(page.viewportSize()!.height * .45);
  await expect(page.locator(".live-identity")).toHaveCount(0);
  await page.getByText("发送选项", {exact:true}).click();
  await expect(page.locator(".next-options-panel")).toBeVisible();
  expect((await log.boundingBox())!.height).toBeGreaterThan(page.viewportSize()!.height * .45);
  await page.getByText("发送选项", {exact:true}).click();
  await page.getByRole("button", {name:"搜索对话",exact:true}).click();
  await expect(page.getByLabel("搜索当前对话")).toBeVisible();
  await page.getByRole("button", {name:"收起搜索",exact:true}).click();
  const composer = page.getByLabel("输入消息");
  if (page.viewportSize()!.width < 900) await composer.tap();
  else await composer.click();
  await expect(composer).toBeFocused();
  if (page.viewportSize()!.width < 900) {
    await expect(page.getByRole("navigation",{name:"移动端导航"})).toBeVisible();
    await page.setViewportSize({width:page.viewportSize()!.width,height:480});
    await expect(page.locator("html")).toHaveAttribute("data-nana-short-viewport", "");
    await expect(page.getByRole("navigation",{name:"移动端导航"})).toBeHidden();
    await expect(composer).toBeFocused();
    await expect(page.getByRole("button",{name:"发送",exact:true})).toBeVisible();
    expect((await log.boundingBox())!.height).toBeGreaterThan(130);
  }
});

for (const confirmation of ["form submit during composition", "IME Enter after compositionend"] as const) {
  test(`Daily chat: ${confirmation} preserves the Chinese draft until an explicit send`, async ({page}) => {
    const state = await installMock(page);
    await open(page, "chat");
    await page.setViewportSize({width: 390, height: 480});
    const composer = page.getByLabel("输入消息", {exact: true});
    const send = page.getByRole("button", {name: "发送", exact: true});
    const prefix = "我想输入";
    const unfinished = prefix + "pin";
    const complete = prefix + "拼音";
    await composer.fill(unfinished);
    await expect(send).toBeEnabled();

    await composer.evaluate((element, scenario) => {
      const input = element as HTMLTextAreaElement;
      input.dispatchEvent(new CompositionEvent("compositionstart", {bubbles: true}));
      if (scenario === "form submit during composition") {
        input.form!.requestSubmit();
        input.dispatchEvent(new CompositionEvent("compositionend", {bubbles: true, data: "拼音"}));
      } else {
        input.dispatchEvent(new CompositionEvent("compositionend", {bubbles: true, data: "拼音"}));
        const confirm = new KeyboardEvent("keydown", {
          key: "Enter", ctrlKey: true, keyCode: 229, bubbles: true, cancelable: true,
        });
        if (confirm.keyCode !== 229 || confirm.isComposing) throw new Error("Invalid IME event fixture");
        input.dispatchEvent(confirm);
      }
    }, confirmation);
    await expect(composer).toHaveValue(unfinished);
    await expect(composer).toBeFocused();
    expect(state.messageBodies ?? []).toHaveLength(0);

    // Replace only the unfinished syllable through the browser's input path.
    await composer.evaluate((element, start) => {
      const input = element as HTMLTextAreaElement;
      input.setSelectionRange(start, input.value.length);
    }, prefix.length);
    await page.keyboard.insertText("拼音");
    await expect(composer).toHaveValue(complete);
    if (confirmation === "IME Enter after compositionend") await composer.press("Control+Enter");
    else await send.click();
    await expect(page.locator(".live-reply")).toContainText(PRIVATE_MARKER);
    expect(state.requests.filter(request => request.method === "POST")).toEqual([
      {method: "POST", path: "messages"},
    ]);
    expect(state.messageBodies?.map(({text}) => text)).toEqual([complete]);
  });
}

test("Daily chat: a transient read failure preserves an editable draft without dispatch", async ({page}) => {
  const state = await installMock(page);
  await open(page);
  await go(page, "chat", "chat");
  const composer = page.getByLabel("输入消息");
  await composer.fill("断线前的草稿");
  await page.route(`**${API}bootstrap`, route => route.abort("failed"), {times:1});
  await page.getByRole("button", {name:"刷新真实状态"}).click();
  await expect(page.getByText("可以先写草稿。连接恢复后才能发送。")).toBeVisible();
  await expect(composer).toHaveValue("断线前的草稿");
  await composer.click();
  await expect(composer).toBeFocused();
  await composer.fill("稍后再发的草稿");
  await expect(composer).toHaveValue("稍后再发的草稿");
  await expect(page.getByRole("button", {name:"发送", exact:true})).toBeDisabled();
  await composer.press("Control+Enter");
  expect(state.requests.filter(request => request.method === "POST")).toHaveLength(0);
  await page.getByRole("button", {name:"重新读取状态"}).click();
  await expect(page.getByRole("button", {name:"发送", exact:true})).toBeEnabled();
  await expect(composer).toHaveValue("稍后再发的草稿");

  await page.route(`**${API}bootstrap`, route => route.abort("failed"), {times:1});
  await page.getByRole("button", {name:"刷新真实状态"}).click();
  await expect(composer).toHaveValue("稍后再发的草稿");
  state.watermark = "fixture-privacy-2";
  await page.getByRole("button", {name:"重新读取状态"}).click();
  await expect(composer).toHaveValue("");
  expect(state.requests.filter(request => request.method === "POST")).toHaveLength(0);
});

test("Daily chat: a failed connection check returns the unsent message to the composer", async ({page}) => {
  const state = await installMock(page);
  await open(page);
  await go(page, "chat", "chat");
  const composer = page.getByLabel("输入消息");
  const send = page.getByRole("button", {name:"发送", exact:true});
  const hasTouch = page.viewportSize()!.width < 900;
  if (hasTouch) await composer.tap();
  await composer.fill("还没有发出的话");
  await expect(composer).toBeFocused();
  await page.route(`**${API}bootstrap`, route => route.abort("failed"), {times:1});
  if (hasTouch) await send.tap();
  else await send.click();
  await expect(page.getByRole("alert")).toContainText("草稿已恢复");
  await expect(composer).toHaveValue("还没有发出的话");
  if (hasTouch) await expect(composer).toBeFocused();
  await expect(send).toBeDisabled();
  expect(state.requests.filter(request => request.method === "POST")).toHaveLength(0);

  await page.getByRole("button", {name:"重新读取状态"}).click();
  await expect(send).toBeEnabled();
  await expect(composer).toHaveValue("还没有发出的话");
  expect(state.requests.filter(request => request.method === "POST")).toHaveLength(0);
  if (hasTouch) await send.tap();
  else await send.click();
  await expect(page.locator(".live-reply")).toContainText(PRIVATE_MARKER);
  expect(state.requests.filter(request => request.method === "POST")).toEqual([
    {method:"POST", path:"messages"},
  ]);
  expect(state.messageBodies?.map(body => body.text)).toEqual(["还没有发出的话"]);
});

test("Daily chat: a rejected model route links to settings and returns to the original draft", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {provider_readiness: true};
  state.providerStatus = {readiness: {state: "READY_LOCAL_GATES"}};
  state.delayMessage = true;
  await open(page, "chat");

  const text = "SYNTHETIC 继续刚才的话题";
  const composer = page.getByLabel("输入消息", {exact: true});
  const send = page.getByRole("button", {name: "发送", exact: true});
  await composer.fill(text);
  await send.click();
  await expect.poll(() => state.messageRoutes?.length).toBe(1);
  const first = state.messageRoutes![0];
  const body = first.request().postDataJSON();
  expect(body.require_model).toBe(true);
  await first.fulfill({status: 200, json: envelope(state, {
    receipt_id: body.idempotency_key, operation: "MESSAGE", state: "REJECTED",
    dispatch_happened: false, error: "CAPABILITY_ROUTE_UNAVAILABLE",
  })});
  await expect(composer).toHaveValue(text);
  await expect(page.getByRole("log", {name: "当前会话"})).toContainText("这次未提交");
  const settings = page.getByRole("button", {name: "查看模型设置", exact: true});
  await expect(settings).toBeVisible({timeout: 3000});
  const originalStatus = page.getByRole("status").filter({hasText: "上次发送未提交"});
  await expect(originalStatus).toContainText("请为文本交流选择默认模型");

  state.providerStatus = {readiness: {state: "CAPABILITY_ROUTE_UNAVAILABLE"}};
  await settings.click();
  const route = page.getByRole("region", {name: "对话模型运行状态", exact: true});
  await expect(route).toContainText("已保存的默认模型");
  await expect(route).toContainText("请为文本交流选择默认模型");
  state.providerStatus = {readiness: {state: "READY_LOCAL_GATES"}};
  const nav = page.getByRole("navigation", {name: "移动端导航", exact: true});
  await nav.getByRole("button", {name: "聊天", exact: true}).click();
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", SUBJECT);
  await expect(composer).toBeEditable();
  await expect(composer).toHaveValue(text);
  await expect(page.getByRole("log", {name: "当前会话"})).toContainText("这次未提交");
  const writes = () => state.requests.filter(request => request.method === "POST");
  expect(writes()).toEqual([{method: "POST", path: "messages"}]);

  state.delayMessage = false;
  await send.click();
  await expect(page.locator(".live-reply").last()).toContainText(PRIVATE_MARKER);
  await expect(settings).toHaveCount(0);
  expect(writes()).toEqual(Array.from({length: 2}, () => ({method: "POST", path: "messages"})));
  const [refused, sent] = state.messageBodies!;
  expect(sent).toMatchObject({text, thread_id: refused.thread_id, expected_revision: refused.expected_revision});
  expect(sent.idempotency_key).not.toBe(refused.idempotency_key);
  await noHorizontalOverflow(page);
});

for (const mode of ["NEWER_DRAFT", "UNKNOWN", "SCOPE_DENIED"] as const) {
  test(`Daily chat: original model refusal preserves the correct draft boundary (${mode})`, async ({page}) => {
    const state = await installMock(page);
    state.capabilities = {provider_readiness:true};
    state.delayMessage = true;
    await open(page, "chat");
    const composer = page.getByLabel("输入消息");
    await composer.fill("原草稿");
    await page.getByRole("button", {name:"发送", exact:true}).click();
    await expect.poll(() => state.messageRoutes?.length).toBe(1);
    if (mode === "NEWER_DRAFT") await composer.fill("较新的草稿");
    const original = state.messageRoutes![0];
    await original.fulfill({status:200, json:envelope(state, {
      receipt_id:original.request().postDataJSON().idempotency_key,
      operation:"MESSAGE",
      state:mode === "UNKNOWN" ? "UNKNOWN" : "REJECTED",
      dispatch_happened:mode === "UNKNOWN",
      error:mode === "SCOPE_DENIED" ? "SCOPE_DENIED" : "PROVIDER_UNCONFIGURED",
    })});
    await expect(page.getByText(mode === "UNKNOWN" ? "等待核验" : "这次未提交", {exact:true})).toBeVisible();
    await expect(composer).toHaveValue(mode === "NEWER_DRAFT" ? "较新的草稿" : "");
    expect(state.messageRoutes).toHaveLength(1);
  });
}

test("SYNTHETIC model catalog: explicit list read fills draft and registers only the chosen model", async ({page}) => {
  const state = await installMock(page);
  state.catalogEnabled = true;
  state.capabilities = {provider_model_discovery:true,provider_configuration_write:true};
  const commands:Record<string,unknown>[]=[];
  await page.route(`**${API}providers/commands`,async route=>{
    const body=route.request().postDataJSON();commands.push(body.command);state.revision++;
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{configuration_revision:5}})});
  });
  await open(page, "models");
  const catalog = page.getByLabel("读取服务商模型");
  await catalog.getByRole("button", {name:/读取 .* 模型/}).click();
  await catalog.getByRole("combobox").selectOption("catalog.new");
  await expect(page.getByLabel("远端 Model ID", {exact:true})).toHaveValue("catalog.new");
  expect(state.requests.filter(r => r.path==="providers/models")).toHaveLength(1);
  expect(state.requests.filter(r => r.method!=="GET")).toHaveLength(0);
  const modelId=await page.getByLabel("模型配置 ID",{exact:true}).inputValue();
  expect(modelId).toMatch(/^model\.catalog-[a-f0-9]{16}$/);
  await page.getByRole('button',{name:'注册模型配置',exact:true}).click();
  await expect.poll(()=>commands.length).toBe(1);
  expect(commands[0].operation).toBe('UPSERT_MODEL');
  expect(commands[0].expected_revision).toBe(4);
  expect(commands[0].model).toMatchObject({model_profile_id:modelId,provider_profile_id:'provider.catalog',remote_model_id:'catalog.new'});
  expect(commands[0].provider).toBeUndefined();expect(commands[0].route).toBeUndefined();
  await expect(page.getByText('最近操作 · 已完成',{exact:true})).toBeVisible();
  await noHorizontalOverflow(page);
});

test("SYNTHETIC catalog cooldown: server wait prevents redundant reads without blocking model choices", async ({page}) => {
  const state=await installMock(page);
  state.catalogEnabled=true;state.catalogProtocol='ANTHROPIC';
  state.capabilities={provider_model_discovery:true,provider_configuration_write:true};
  const reads:(string|null)[]=[];
  await page.route(`**${API}providers/models?*`,async route=>{
    const cursor=new URL(route.request().url()).searchParams.get('after_id');reads.push(cursor);
    return route.fulfill({status:200,json:envelope(state,{provider_profile_id:'provider.catalog',profile_revision:1,
      models:cursor?['native/new']:['native/first'],truncated:!cursor,next_after_id:cursor?null:'native/first',...(cursor?{continued_after_id:cursor}:{}),
      retry_after_ms:10000})});
  });
  await open(page,'models');
  await page.clock.install({time:new Date("2030-01-01T00:00:00Z")});
  await page.clock.pauseAt(new Date("2030-01-01T00:00:01Z"));
  const catalog=page.getByLabel('读取服务商模型');
  const read=catalog.getByRole('button',{name:/读取 .* 模型/});
  await read.click();
  const next=catalog.getByRole('button',{name:/下一批模型/});
  await expect(next).toBeDisabled();await expect(read).toBeDisabled();
  await expect(catalog).toContainText('10 秒后可再次读取');
  await catalog.getByRole('combobox').selectOption('native/first');
  await expect(page.getByLabel('远端 Model ID',{exact:true})).toHaveValue('native/first');
  await page.clock.runFor(9000);await expect(next).toBeDisabled();
  expect(reads).toEqual([null]);
  await page.clock.runFor(1000);await expect(next).toBeEnabled();await expect(read).toBeEnabled();
  expect(reads).toEqual([null]); // No automatic retry at expiry.
  await next.click();await expect(catalog).toContainText('服务商当前列表已读完');
  expect(reads).toEqual([null,'native/first']);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC native catalog: explicit next page, failed page preserves choices and selected protocol", async ({page}) => {
  const state=await installMock(page);
  state.catalogEnabled=true;state.catalogProtocol='ANTHROPIC';
  state.capabilities={provider_model_discovery:true,provider_configuration_write:true};
  const reads:(string|null)[]=[],commands:Record<string,any>[]=[];
  await page.route(`**${API}providers/models?*`,async route=>{
    const cursor=new URL(route.request().url()).searchParams.get('after_id');reads.push(cursor);
    if(reads.length===2)return route.fulfill({status:429,json:{code:'PROVIDER_CATALOG_WAIT'}});
    return route.fulfill({status:200,json:envelope(state,{provider_profile_id:'provider.catalog',profile_revision:1,
      models:cursor?['native/new']:['native/z','native/a'],truncated:!cursor,next_after_id:cursor?null:'native/a',...(cursor?{continued_after_id:cursor}:{}),
      qualification:'NOT_ESTABLISHED',inference_calls:0})});
  });
  await page.route(`**${API}providers/commands`,async route=>{
    const body=route.request().postDataJSON();commands.push(body.command);state.revision++;
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{configuration_revision:5}})});
  });
  await open(page,'models');const catalog=page.getByLabel('读取服务商模型');
  await catalog.getByRole('button',{name:/读取 .* 模型/}).click();
  await expect(catalog).toContainText('服务商还有后续页面');
  expect(reads).toEqual([null]);
  await catalog.getByRole('combobox').selectOption('native/z');
  await page.getByRole('combobox',{name:'用途',exact:true}).selectOption('VISION');
  await catalog.getByRole('button',{name:/下一批模型/}).click();
  await expect(catalog.getByRole('button',{name:/下一批模型/})).toBeEnabled();
  await expect(catalog.getByRole('combobox')).toHaveValue('native/z');
  expect(reads).toEqual([null,'native/a']);
  await catalog.getByRole('button',{name:/下一批模型/}).click();
  await expect(catalog).toContainText('已读取 3 个模型');
  await expect(catalog).toContainText('服务商当前列表已读完');
  await expect(catalog.getByRole('button',{name:/下一批模型/})).toHaveCount(0);
  await catalog.getByRole('combobox').selectOption('native/new');
  await expect(page.getByRole('combobox',{name:'供应商预设',exact:true})).toHaveValue('anthropic');
  await expect(page.getByRole('combobox',{name:'用途',exact:true})).toHaveValue('COGNITION');
  await expect(page.getByLabel('已确认的 Base URL',{exact:true})).toHaveValue('https://provider-a.example/v1');
  expect(commands).toEqual([]);
  await page.getByRole('button',{name:'注册模型配置',exact:true}).click();
  await expect.poll(()=>commands.length).toBe(1);
  expect(commands[0].model).toMatchObject({provider_profile_id:'provider.catalog',remote_model_id:'native/new',
    operations:['COGNITION'],input_modalities:['TEXT'],output_modalities:['TEXT']});
  expect(reads).toEqual([null,'native/a','native/a']);
  expect(state.requests.filter(r=>r.method!=='GET')).toHaveLength(0); // Model write is captured by its own route above.
  expect(commands[0].provider).toBeUndefined();expect(commands[0].route).toBeUndefined();
  expect(await page.evaluate(()=>Object.keys(localStorage).some(k=>/catalog/i.test(k)))).toBe(false);
  await noHorizontalOverflow(page);
});

for(const scenario of ['TRUNCATED','FOREIGN_PROFILE'] as const) test(`SYNTHETIC catalog completion: ${scenario}`,async({page})=>{
  const state=await installMock(page);state.catalogEnabled=true;
  state.capabilities={provider_model_discovery:true};
  let reads=0;
  await page.route(`**${API}providers/models?*`,async route=>{
    reads++;
    return route.fulfill({status:200,json:envelope(state,{provider_profile_id:scenario==='FOREIGN_PROFILE'?'provider.foreign':'provider.catalog',
      profile_revision:1,models:['partial.model'],truncated:true,next_after_id:null})});
  });
  await open(page,'models');const catalog=page.getByLabel('读取服务商模型');
  await catalog.getByRole('button',{name:/读取 .* 模型/}).click();
  if(scenario==='TRUNCATED')await expect(catalog).toContainText('列表尚未完整，可手动填写未显示的模型名称');
  else await expect(catalog.getByRole('button',{name:/读取 .* 模型/})).toBeEnabled();
  await expect(catalog.getByRole('combobox')).toHaveCount(scenario==='TRUNCATED'?1:0);
  await expect(catalog.getByRole('button',{name:/下一批模型/})).toHaveCount(0);
  expect(reads).toBe(1);expect(state.requests.filter(r=>r.method!=='GET')).toHaveLength(0);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC model catalog: partial results stay honest and permit an unlisted model draft", async ({page}) => {
  const state=await installMock(page);
  state.catalogEnabled=true;state.catalogTruncated=true;
  state.capabilities={provider_model_discovery:true,provider_configuration_write:true};
  await open(page,"models");
  const catalog=page.getByLabel("读取服务商模型");
  await catalog.getByRole("button",{name:/读取 .* 模型/}).click();
  await expect(catalog).toContainText("列表尚未完整，可手动填写未显示的模型名称");
  await page.getByRole("button",{name:"添加供应商草稿",exact:true}).click();
  await page.getByLabel("远端 Model ID",{exact:true}).fill("native.unlisted-model");
  await expect(page.getByLabel("远端 Model ID",{exact:true})).toHaveValue("native.unlisted-model");
  expect(state.requests.filter(r=>r.path==="providers/models")).toHaveLength(1);
  expect(state.requests.filter(r=>r.method!=="GET")).toHaveLength(0);

});

test("SYNTHETIC older-memory search: explicit scoped read, no memory write", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {memory_search:true};
  state.memorySearchRows = [{memory_id:"older-memory", text:"SYNTHETIC 共同整理了星图，后续回到旧项目",
    memory_type:"EPISODIC", privacy_class:"PROJECT", source_evidence_id:"older-source", created_at_us:1792940400000000}];
  await open(page, "memories");
  await page.getByLabel("搜索记忆", {exact:true}).fill("整理了星图");
  await page.getByRole("button", {name:"查找更早记忆"}).click();
  await expect(page.locator(".v3-memory-center")).toContainText("后续回到旧项目");
  await expect(page.locator(".v3-memory-overview")).toContainText("最多显示64条");
  expect(state.requests.filter(r => r.method==="POST")).toEqual([{method:"POST",path:"memories/search"}]);
  await page.getByLabel("搜索记忆", {exact:true}).fill("");
  await expect(page.locator(".v3-memory-center")).not.toContainText("后续回到旧项目");
  await noHorizontalOverflow(page);
});

test("SYNTHETIC older-memory search: archive failure clears prior results and permits retry", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {memory_search:true};
  state.memorySearchRows = [{memory_id:"older-memory", text:"SYNTHETIC 星图归档正文",
    memory_type:"EPISODIC", privacy_class:"PROJECT", source_evidence_id:"older-source", created_at_us:1792940400000000}];
  let unavailable = false;
  await page.route(`**${API}memories/search`, route => unavailable
    ? route.fulfill({status:409, json:{code:"MEMORY_ARCHIVE_UNAVAILABLE"}})
    : route.fallback());
  await open(page, "memories");
  await page.getByLabel("搜索记忆", {exact:true}).fill("星图归档");
  const search = page.getByRole("button", {name:"查找更早记忆", exact:true});
  const results = page.locator(".v3-memory-center");

  await search.click();
  await expect(results).toContainText("星图归档正文");
  unavailable = true;
  await search.click();
  await expect(results.getByRole("status")).toHaveText("归档记忆暂时无法读取，请稍后重试。 当前只显示最近记忆。");
  await expect(results).not.toContainText("星图归档正文");
  await expect(results).not.toContainText("已从全部获准记录中按原文查找");

  unavailable = false;
  state.memorySearchRows = [];
  await search.click();
  await expect(results).toContainText("已从全部获准记录中按原文查找");
  await expect(results.getByRole("status")).toHaveCount(0);
  await expect(results).not.toContainText("星图归档正文");
  await noHorizontalOverflow(page);
});

test("SYNTHETIC memory view: an unavailable or stale projection requires a fresh read", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {memory_search:true, memory_notes:true};
  let coverage = "UNAVAILABLE";
  await page.route(`**${API}views/memories`, route => route.fulfill({status:200, json:{
    ...envelope(state, viewData(state, "memories")), coverage,
  }}));
  await open(page, "memories");
  const status = page.getByRole("region", {name:"记忆读取状态", exact:true});
  await expect(status.getByRole("status")).toHaveText("宿主暂时无法读取记忆视图，请稍后重试。");
  await expect(page.getByText(MEMORY_A, {exact:true})).toHaveCount(0);
  await expect(page.getByRole("button", {name:"查找更早记忆", exact:true})).toHaveCount(0);

  coverage = "STALE";
  const refresh = status.getByRole("button", {name:"重新读取记忆", exact:true});
  await refresh.click();
  await expect(status.getByRole("status")).toHaveText("记忆来源已更新，请重新读取记忆。");
  await expect(page.getByRole("button", {name:"写一条备注", exact:true})).toHaveCount(0);

  coverage = "CURRENT";
  await refresh.click();
  await expect(status).toHaveCount(0);
  await expect(page.getByText(MEMORY_A, {exact:true})).toBeVisible();
  await expect(page.getByRole("button", {name:"查找更早记忆", exact:true})).toBeVisible();
  expect(state.requests.filter(({method}) => method === "POST")).toHaveLength(0);
  await noHorizontalOverflow(page);
});

test("Memory correction from older search returns to the source of the current note", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {memory_search: true, memory_notes: true};
  const oldText = "SYNTHETIC 项目约定周三";
  const newText = "SYNTHETIC 改为周五";
  const original = {
    memory_id: "original-note", text: oldText, memory_type: "SEMANTIC", epistemic_kind: "STATEMENT",
    assessment: "CURRENT", privacy_class: "PROJECT", source_evidence_id: "older-note-source",
    created_at_us: 1792940400000000, user_provided_note: true,
  };
  state.noteRows = [];
  state.memorySearchRows = [original];
  await open(page, "memories");
  await page.getByLabel("搜索记忆", {exact: true}).fill("项目约定");
  await page.getByRole("button", {name: "查找更早记忆", exact: true}).click();
  const cards = page.locator(".v3-memory-card");
  await cards.filter({hasText: oldText}).click();
  const detail = page.getByRole("region", {name: "记忆详情", exact: true});
  await expect(detail).toContainText("older-note-source");

  await page.getByRole("button", {name: "更新这条备注", exact: true}).click();
  await page.getByLabel("记忆草稿内容").fill(newText);
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  state.memorySearchRows = [];
  await page.getByRole("button", {name: "保存备注", exact: true}).click();
  await expect(page.getByLabel("用户提供的记忆草稿")).toHaveCount(0);
  expect(state.noteRows?.map(row => row.text)).toEqual([newText]);
  await expect(cards.filter({hasText: oldText})).toHaveCount(0, {timeout: 3000});
  const current = cards.filter({hasText: newText});
  await expect(current).toContainText("当前备注");
  await current.click();
  await expect(detail).toContainText("fixture-note-source");
  await expect(detail).not.toContainText("older-note-source");

  const outOfScopeText = "SYNTHETIC 当前会话不可读的备注";
  state.noteRows = [{...state.noteRows![0], text: outOfScopeText, privacy_class: "PERSONAL"}];
  await page.getByRole("button", {name: "刷新真实状态", exact: true}).click();
  await expect(cards).toHaveCount(0);
  await expect(detail).toHaveCount(0);
  await expect(page.getByText("当前授权范围没有可展示的记忆", {exact: false})).toBeVisible();
  await expect(page.getByText(outOfScopeText, {exact: true})).toHaveCount(0);
  const requests = state.requests.filter(request => request.method === "POST");
  expect(requests).toEqual([{method: "POST", path: "memories/search"}, {method: "POST", path: "memories/notes"}]);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC note retention: explicit consent, verified save and current-note correction",async({page})=>{
  const state=await installMock(page);state.capabilities={memory_notes:true};state.noteRows=[];
  await open(page,"memories");
  await page.getByRole("button",{name:"写一条备注",exact:true}).click();
  await page.getByLabel("记忆草稿内容").fill("SYNTHETIC 项目约定为周三");
  await expect(page.getByRole("button",{name:"保存备注",exact:true})).toBeDisabled();
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  await page.getByRole("button",{name:"保存备注",exact:true}).click();
  await expect(page.locator(".v3-memory-card")).toHaveCount(1);
  await expect(page.locator(".v3-memory-card")).toContainText("你提供的备注");
  await page.locator(".v3-memory-card").click();
  await page.getByRole("button",{name:"更新这条备注",exact:true}).click();
  await expect(page.getByLabel("备注保存范围").locator('option[value="PUBLIC"]')).toHaveCount(0);
  await page.getByLabel("记忆草稿内容").fill("SYNTHETIC 项目约定改为周五");
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  await page.getByRole("button",{name:"保存备注",exact:true}).click();
  await expect(page.locator(".v3-memory-card")).toHaveCount(1);
  await expect(page.locator(".v3-memory-card")).toContainText("周五");
  expect(state.requests.filter(r=>r.method==="POST")).toEqual([{method:"POST",path:"memories/notes"},{method:"POST",path:"memories/notes"}]);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC note privacy change requires fresh consent and starts a clean next draft", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {memory_notes:true};
  state.noteRows = [];
  await open(page, "memories");
  const newNote = page.getByRole("button", {name:"写一条备注", exact:true});
  const scope = page.getByLabel("备注保存范围");
  const consent = page.getByLabel("同意将这条用户备注保存到云端记忆");
  const save = page.getByRole("button", {name:"保存备注", exact:true});
  await newNote.click();
  await page.getByLabel("记忆草稿内容").fill("SYNTHETIC consent tied to the selected scope");
  await expect(scope).toHaveValue("PROJECT");
  await consent.check();
  await scope.selectOption("PUBLIC");
  await expect(consent).not.toBeChecked();
  await expect(save).toBeDisabled();
  expect(state.requests.filter(row => row.method === "POST")).toHaveLength(0);
  await consent.check();
  await save.click();
  await expect(page.locator(".v3-memory-card")).toHaveCount(1);
  await page.locator(".v3-memory-card").click();
  await page.getByRole("button", {name:"更新这条备注", exact:true}).click();
  await expect(scope).toHaveValue("PUBLIC");
  await newNote.click();
  await expect(scope).toHaveValue("PROJECT");
  await expect(consent).not.toBeChecked();
  expect(state.requests.filter(row => row.method === "POST")).toHaveLength(1);
});

test("SYNTHETIC note UNKNOWN: verify the original receipt without another write",async({page})=>{
  const state=await installMock(page);state.capabilities={memory_notes:true};state.noteRows=[];state.noteUnknown=true;
  await open(page,"memories");
  await page.getByRole("button",{name:"写一条备注",exact:true}).click();
  await page.getByLabel("记忆草稿内容").fill("SYNTHETIC 网络中断后的同一备注");
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  await page.getByRole("button",{name:"保存备注",exact:true}).click();
  await expect(page.getByRole("button",{name:"核验这次保存",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"保存备注",exact:true})).toBeDisabled();
  await expect(page.getByLabel("记忆草稿内容")).toBeDisabled();
  state.noteResolved=true;
  await page.getByRole("button",{name:"核验这次保存",exact:true}).click();
  await expect(page.getByLabel("用户提供的记忆草稿")).toHaveCount(0);
  expect(state.requests.filter(r=>r.path==="memories/notes")).toHaveLength(1);
  expect(state.requests.filter(r=>r.path.startsWith("receipts/") && r.method==="GET")).toHaveLength(1);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC note admission conflict: no false UNKNOWN or automatic second POST",async({page})=>{
  const state=await installMock(page);state.capabilities={memory_notes:true};state.noteRows=[];state.noteReject=true;
  await open(page,"memories");
  await page.getByRole("button",{name:"写一条备注",exact:true}).click();
  await page.getByLabel("记忆草稿内容").fill("SYNTHETIC rejected before note admission");
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  await page.getByRole("button",{name:"保存备注",exact:true}).click();
  await expect(page.getByRole("button",{name:"核验这次保存",exact:true})).toHaveCount(0);
  await expect(page.getByRole("button",{name:"保存备注",exact:true})).toBeEnabled();
  expect(state.requests.filter(r=>r.path==="memories/notes")).toHaveLength(1);
  expect(state.noteRows).toEqual([]);
});


test("SYNTHETIC retention: connection opt-in survives sends, excludes personal and clears on run change", async ({ page }, info) => {
  const state = await installMock(page);
  state.capabilities = { shared_life_retention: true };
  state.privacyScope = ["PUBLIC", "PROJECT", "PERSONAL"];
  await open(page, "chat");
  await page.locator(".next-send-options summary").click();
  const continuous = page.getByLabel("记住后续对话（本次连接）", { exact: false });
  const personal = page.getByLabel("本次包含个人内容", { exact: false });
  const once = page.getByLabel("记住这次共同经历", { exact: false });
  await expect(continuous).not.toBeChecked();
  await continuous.check();
  const send = async (text: string, keyboard = false) => {
    if (await page.locator(".next-send-options").getAttribute("open") !== null)
      await page.locator(".next-send-options summary").click();
    await page.getByLabel("输入消息").fill(text);
    if (keyboard) await page.getByLabel("输入消息").press("Control+Enter");
    else await page.getByRole("button", { name: "发送", exact: true }).click();
    await expect(page.getByRole("button", { name: "发送", exact: true })).toBeDisabled();
    await expect(continuous).toBeEnabled();
  };
  await send("SYNTHETIC first retained project turn");
  await expect(continuous).toBeChecked();
  await send("SYNTHETIC second retained project turn", true);
  await page.screenshot({path: `test-results/408-${info.project.name}-chat.png`});
  expect(state.messageBodies?.map(body => body.retain_shared_life)).toEqual([true, true]);
  await page.locator(".next-send-options summary").click();
  await personal.check();
  await expect(continuous).toBeDisabled();
  await expect(continuous).not.toBeChecked();
  await expect(once).not.toBeChecked();
  await send("SYNTHETIC explicitly personal not retained");
  expect(state.messageBodies?.at(-1)?.privacy_class).toBe("PERSONAL");
  expect(state.messageBodies?.at(-1)?.retain_shared_life).toBe(false);
  await expect(continuous).toBeChecked();
  state.capabilities.shared_life_retention = false;
  await page.getByRole("button", { name: "刷新真实状态", exact: true }).click();
  await expect(continuous).toHaveCount(0);
  state.capabilities.shared_life_retention = true;
  await page.getByRole("button", { name: "刷新真实状态", exact: true }).click();
  await expect(continuous).not.toBeChecked();
  await page.locator(".next-send-options summary").click();
  await continuous.check();
  await page.locator(".next-send-options summary").click();
  state.run = "c".repeat(32);
  await page.getByRole("button", { name: "刷新真实状态", exact: true }).click();
  await expect(continuous).not.toBeChecked();
  await expect(once).not.toBeChecked();
  await send("SYNTHETIC after run change");
  expect(state.messageBodies?.at(-1)?.retain_shared_life).toBe(false);
  const persisted = await page.evaluate(() => JSON.stringify(localStorage));
  expect(persisted).not.toContain("retained project turn");
  expect(persisted).not.toContain("rememberConnection");
});


test("SYNTHETIC stream: final receipt replaces provisional text, interruption never retries", async ({page},info)=>{
  const state=await installMock(page);
  state.capabilities={chat_streaming:true};
  await open(page,"chat");
  await expect(page.getByRole("button",{name:"逐字回复 · 开"})).toHaveAttribute("aria-pressed","true");
  await page.getByLabel("输入消息").fill("SYNTHETIC stream turn");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect(page.getByText("SYNTHETIC 最终核验回复",{exact:true})).toBeVisible();
  await expect(page.getByText("SYNTHETIC 临时生成文字",{exact:true})).toHaveCount(0);
  state.streamInterrupted=true;
  await page.getByLabel("输入消息").fill("SYNTHETIC interrupted turn");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect(page.getByText("这条消息的结果还不能确认。先核验原回执，不重复发送。",{exact:true})).toBeVisible();
  await expect(page.getByText("SYNTHETIC 临时生成文字",{exact:true})).toHaveCount(0);
  expect(state.requests.filter(r=>r.path==="messages/stream" && r.method==="POST")).toHaveLength(2);
  expect(state.requests.filter(r=>r.path==="messages" && r.method==="POST")).toHaveLength(0);
  await expect(page.getByLabel("输入消息")).toBeEnabled();
  state.streamInterrupted=false;
  await page.getByLabel("输入消息").fill("SYNTHETIC independent message after UNKNOWN");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  // The first turn already has identical text; wait for the new turn.
  await expect(page.getByText("SYNTHETIC 最终核验回复",{exact:true})).toHaveCount(2);
  expect(state.requests.filter(r=>r.path==="messages/stream" && r.method==="POST")).toHaveLength(3);
  expect(new Set(state.messageBodies?.map(body=>body.client_request_id)).size).toBe(3);
  await noHorizontalOverflow(page);
  await page.screenshot({path:`test-results/409-${info.project.name}-stream.png`});
  expect(await page.evaluate(()=>JSON.stringify(localStorage))).not.toContain("interrupted turn");
});


test("SYNTHETIC in-flight controls: pause stays usable without unlocking the pending message",async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  await open(page,"chat");
  await page.getByLabel("输入消息").fill("SYNTHETIC waiting model request");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect.poll(()=>Boolean(state.messageRoute)).toBe(true);
  await go(page,"settings");
  const pause=page.getByRole("button",{name:"暂停自主调度",exact:true});
  await expect(pause).toBeEnabled();
  await expect(page.getByRole("button",{name:"恢复调度",exact:true})).toBeDisabled();
  await pause.click();
  await expect.poll(()=>state.requests.filter(r=>r.path==="commands" && r.method==="POST").length).toBe(1);
  await expect(pause).toBeEnabled();
  await go(page,"chat");
  await expect(page.getByRole("button",{name:"发送",exact:true})).toBeDisabled();
  const body=state.messageRoute!.request().postDataJSON();
  await state.messageRoute!.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:"VERIFIED",dispatch_happened:true,result:{text:"SYNTHETIC finished after manager control"}})});
  await expect(page.getByText("SYNTHETIC finished after manager control",{exact:true})).toBeVisible();
  expect(state.requests.filter(r=>r.path==="messages" && r.method==="POST")).toHaveLength(1);
});

test("SYNTHETIC complete retained long reply restores and withdrawal removes it",async({page})=>{
  const state=await installMock(page);
  const reply="SYNTHETIC_LONG_RESTORE "+"complete explanation. ".repeat(550)+"🌙".repeat(1000);
  state.capabilities={conversation_history:true,conversation_feedback:true};
  state.history={items:[{exchange_record_id:"long-retained",user_text:"SYNTHETIC retained discussion",reply_text:reply,created_at_us:1793026800000000}]};
  await open(page,"chat");
  await expect(page.locator(".live-reply > p").first()).toHaveText(reply);
  await expect(page.getByRole("button",{name:"评价这条回复"})).toHaveCount(0);
  await noHorizontalOverflow(page);
  await page.reload();
  await expect(page.locator(".live-reply > p").first()).toHaveText(reply);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain("SYNTHETIC_LONG_RESTORE");
  state.history={items:[],pending_receipts:[]};state.watermark="fixture-long-withdrawn";
  await page.getByRole("button",{name:"刷新真实状态"}).click();
  await expect(page.locator(".live-turn")).toHaveCount(0);
  expect(state.requests.filter(x=>x.method!=="GET")).toEqual([]);
});

test("SYNTHETIC explicit reply feedback saves once and UNKNOWN only checks its receipt",async({page})=>{
  const state=await installMock(page);
  state.capabilities={conversation_history:true,conversation_feedback:true};
  state.history={items:[{exchange_record_id:"feedback-exchange",message_id:"feedback-message",user_text:"SYNTHETIC retained hello",reply_text:"SYNTHETIC retained reply",created_at_us:1793026800000000}]};
  let posts=0, receiptId="",checks=0;
  await page.route(`**${API}conversation/feedback`,async route=>{
    posts++;
    const body=route.request().postDataJSON();receiptId=body.idempotency_key;
    expect(body.consent).toBe(true);
    expect(body.sample.review_target).toBe("feedback-exchange");
    expect(body.sample.reason_tags).toEqual(["TOO_VERBOSE"]);
    await route.fulfill({status:200,json:envelope(state,{receipt_id:receiptId,state:"UNKNOWN",dispatch_happened:true,result:{}})});
  });
  await page.route(`**${API}receipts/*`,async route=>{
    checks++;expect(route.request().url()).toContain(receiptId);
    await route.fulfill({status:200,json:envelope(state,{receipt_id:receiptId,state:"VERIFIED",dispatch_happened:true,result:{state:"EXPLICIT_FEEDBACK_SAVED",delivery_proven:false}})});
  });
  await open(page,"chat");
  await page.getByRole("button",{name:"评价这条回复"}).click();
  await page.getByRole("button",{name:"保存：有点啰嗦"}).click();
  await expect(page.getByText("保存结果待核验，不会重复提交",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"保存：有点啰嗦"})).toHaveCount(0);
  await page.getByRole("button",{name:"核验这条评价"}).click();
  await expect(page.getByText("评价已保存",{exact:true})).toBeVisible();
  expect(posts).toBe(1);expect(checks).toBe(1);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain("SYNTHETIC retained reply");
  await noHorizontalOverflow(page);
});

for (const [mode, label] of [
  ["EXPLICIT_RECALL", "明确回忆"], ["NATURAL_REFERENCE", "自然呼应"],
  ["IMPLICIT_REFERENCE", "放在心里"], ["DO_NOT_MENTION", "暂不提及"],
] as const) {
  test(`SYNTHETIC four memory-use feedback ${mode} binds source and verifies UNKNOWN without resending`, async ({page}) => {
    const state = await installMock(page);
    state.capabilities = {conversation_history: true, conversation_feedback: true, memory_use_feedback: true};
    state.history = {items: [{exchange_record_id: "memory-feedback-exchange", user_text: "SYNTHETIC retained question",
      reply_text: "SYNTHETIC retained reply", created_at_us: 1793026800000000,
      memory_use_delivery_proven: false,
      memory_use_sources: [{memory_id: "memory-source-note", excerpt: "SYNTHETIC retained ORCHID note"}]}]};
    let posts = 0, checks = 0, receiptId = "";
    await page.route(`**${API}conversation/feedback`, async route => {
      posts++;
      const body = route.request().postDataJSON();
      receiptId = body.idempotency_key;
      expect(body.consent).toBe(true);
      expect(body.sample.review_target).toBe("memory-feedback-exchange");
      expect(body.sample.memory_use).toEqual({memory_id: "memory-source-note", mode});
      expect(body.sample.human_judgment).toBe("PARTIAL");
      expect(body.sample.reason_tags).toEqual([]);
      await route.fulfill({status: 200, json: envelope(state, {receipt_id: receiptId, state: "UNKNOWN", dispatch_happened: true, result: {}})});
    });
    await page.route(`**${API}receipts/*`, async route => {
      checks++;
      expect(route.request().url()).toContain(receiptId);
      await route.fulfill({status: 200, json: envelope(state, {receipt_id: receiptId, state: "VERIFIED", dispatch_happened: true,
        result: {state: "EXPLICIT_FEEDBACK_SAVED", delivery_proven: false}})});
    });
    await open(page, "chat");
    await page.getByRole("button", {name: "评价这条回复"}).click();
    await expect(page.getByRole("button", {name: `保存：${label}`, exact: true})).toHaveCount(0);
    await page.getByLabel("选择关联记忆").selectOption("memory-source-note");
    await page.getByRole("button", {name: `保存：${label}`, exact: true}).click();
    await expect(page.getByRole("button", {name: `保存：${label}`, exact: true})).toHaveCount(0);
    await page.getByRole("button", {name: "核验这条记忆偏好"}).click();
    await expect(page.getByText("记忆使用偏好已保存", {exact: true})).toBeVisible();
    expect(posts).toBe(1); expect(checks).toBe(1);
    expect(await page.evaluate(() => JSON.stringify(Object.entries(localStorage)))).not.toContain("SYNTHETIC retained ORCHID note");
    await noHorizontalOverflow(page);
  });
}


test("SYNTHETIC local chat inbox waits, can cancel, and sends remaining turns in order",async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  await open(page,"chat");
  const input=page.getByLabel("输入消息");
  await input.fill("SYNTHETIC first turn");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect.poll(()=>Boolean(state.messageRoute)).toBe(true);
  await input.fill("SYNTHETIC cancel this queued turn");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect(page.getByText("等前一条回复后再发送；现在还没有送出。",{exact:true})).toBeVisible();
  expect(state.messageBodies).toHaveLength(1);
  await page.getByRole("button",{name:"取消这条待发消息"}).click();
  await expect(page.getByText("等前一条回复后再发送；现在还没有送出。",{exact:true})).toHaveCount(0);
  await input.fill("SYNTHETIC second turn");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  expect(state.messageBodies).toHaveLength(1);
  const firstBody=state.messageRoutes![0].request().postDataJSON();
  await state.messageRoutes![0].fulfill({status:200,json:envelope(state,{receipt_id:firstBody.client_request_id,
    state:"VERIFIED",dispatch_happened:true,result:{text:"SYNTHETIC first acknowledged"}})});
  await expect.poll(()=>state.messageRoutes?.length).toBe(2);
  const secondBody=state.messageRoutes![1].request().postDataJSON();
  expect(secondBody.text).toBe("SYNTHETIC second turn");
  expect(secondBody.client_request_id).not.toBe(firstBody.client_request_id);
  await state.messageRoutes![1].fulfill({status:200,json:envelope(state,{receipt_id:secondBody.client_request_id,
    state:"VERIFIED",dispatch_happened:true,result:{text:"SYNTHETIC second acknowledged"}})});
  await expect(page.getByText("SYNTHETIC second acknowledged",{exact:true})).toBeVisible();
  expect(state.messageBodies?.map(body=>body.text)).toEqual(["SYNTHETIC first turn","SYNTHETIC second turn"]);
});

for(const lost of [false,true])test(`SYNTHETIC queued sequence ${lost?'UNKNOWN verifies parent':'one bound reply'}`,async({page})=>{
  const state=await installMock(page);state.delayMessage=true;state.capabilities={conversation_sequence:true};
  let posts=0,reads=0,parent='',members:Array<{client_message_id:string;text:string}>=[];
  const completed=()=>({receipt_id:parent,operation:'MESSAGE_SEQUENCE',state:'VERIFIED',dispatch_happened:true,result:{
    state:'SUBJECT_SEQUENCE_REVIEWED',coalesced:true,external_delivery:false,results:members.map((m,i)=>({
      client_message_id:m.client_message_id,message_memory_id:'batch-memory-'+i,
      state:i===2?'SHADOW_REPLY_CANDIDATE':'SHADOW_INPUT_REVIEWED_NO_REPLY',
      render_state:i===2?'UNVERIFIED_MODEL_WORDING':'DEFERRED_TO_CONTINUATION',
      text:i===2?'SYNTHETIC one reply to the three inputs':null,raw_body_persisted:false,
      respond_to_memory_ids:i===2?members.map((_,j)=>'batch-memory-'+j):[],external_delivery:false,
    }))}});
  await page.route(`**${API}messages/sequence`,route=>{
    const body=route.request().postDataJSON();posts++;parent=body.client_request_id;members=body.messages;
    expect(body.privacy_class).toBe('PROJECT');expect(body.retain_shared_life || false).toBe(false);
    expect(members.map(m=>m.text)).toEqual(['SYNTHETIC burst one','SYNTHETIC burst two','SYNTHETIC burst three']);
    expect(parent).toBe(members[2].client_message_id);expect(new Set(members.map(m=>m.client_message_id)).size).toBe(3);
    return lost?route.abort('failed'):route.fulfill({status:200,json:envelope(state,completed())});
  });
  await page.route(`**${API}receipts/*`,route=>{
    expect(route.request().url().split('/').at(-1)).toBe(parent);reads++;
    return route.fulfill({status:200,json:envelope(state,reads===1?{receipt_id:parent,operation:'MESSAGE_SEQUENCE',state:'UNKNOWN',dispatch_happened:true}:completed())});
  });
  await open(page,'chat');const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC first already active');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect.poll(()=>Boolean(state.messageRoute)).toBe(true);
  for(const text of ['SYNTHETIC burst one','SYNTHETIC burst two','SYNTHETIC burst three']){
    await input.fill(text);await page.getByRole('button',{name:'发送',exact:true}).click();
  }
  expect(posts).toBe(0);
  const first=state.messageRoute!.request().postDataJSON();
  await state.messageRoute!.fulfill({status:200,json:envelope(state,{receipt_id:first.client_request_id,state:'VERIFIED',
    dispatch_happened:true,result:{text:'SYNTHETIC first response complete'}})});
  await expect.poll(()=>posts,{timeout:1500}).toBe(1);
  if(lost){
    const verify=page.getByRole('button',{name:'核验这条回执',exact:true});await expect(verify).toHaveCount(1);
    await verify.click();await expect.poll(()=>reads).toBe(1);expect(posts).toBe(1);
    await expect(verify).toBeVisible();await verify.click();await expect.poll(()=>reads).toBe(2);
    for(const text of ['SYNTHETIC burst one','SYNTHETIC burst two','SYNTHETIC burst three'])await expect(page.getByText(text,{exact:true})).toHaveCount(0);
  }
  await expect(page.getByText('SYNTHETIC one reply to the three inputs',{exact:true})).toBeVisible();
  expect(state.messageBodies).toHaveLength(1);expect(posts).toBe(1);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain('SYNTHETIC burst');
  await noHorizontalOverflow(page);
});

for(const boundary of ['RETENTION','PRIVACY','WIRE'] as const)test(`SYNTHETIC queued sequence keeps ${boundary} boundaries before dispatch`,async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:true,shared_life_retention:true};
  state.privacyScope=['PUBLIC','PROJECT','PERSONAL'];state.roles=['READER','CONVERSATION','PRIVATE_CONTEXT'];
  let sequences=0;await page.route(`**${API}messages/sequence`,route=>{sequences++;return route.abort('failed');});
  await open(page,'chat');const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC active before split');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect.poll(()=>state.messageRoutes?.length).toBe(1);
  if(boundary!=='WIRE')await page.locator('.next-send-options > summary').click();
  const texts=boundary==='WIRE'?['月'.repeat(2048),'光'.repeat(2048)]:['SYNTHETIC first scope','SYNTHETIC changed scope','SYNTHETIC last scope'];
  for(let i=0;i<texts.length;i++){
    await input.fill(texts[i]);
    if(i===1 && boundary==='RETENTION')await page.getByLabel('记住这次共同经历',{exact:false}).check();
    if(i===1 && boundary==='PRIVACY')await page.getByLabel('本次包含个人内容',{exact:false}).check();
    await page.getByRole('button',{name:'发送',exact:true}).click();
  }
  for(let i=0;i<=texts.length;i++){
    await expect.poll(()=>state.messageRoutes?.length).toBe(i+1);
    const route=state.messageRoutes![i],body=route.request().postDataJSON();
    await route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{text:'SYNTHETIC individual scope reply '+i}})});
  }
  await expect(page.getByText('SYNTHETIC individual scope reply '+texts.length,{exact:true})).toBeVisible();
  expect(sequences).toBe(0);const queued=state.messageBodies!.slice(1);
  expect(queued.map(m=>m.text)).toEqual(texts);
  if(boundary==='RETENTION')expect(queued.map(m=>m.retain_shared_life)).toEqual([false,true,false]);
  if(boundary==='PRIVACY')expect(queued.map(m=>m.privacy_class)).toEqual(['PROJECT','PERSONAL','PROJECT']);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC local chat inbox clears queued text after an unknown original receipt",async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  await open(page,"chat");
  const input=page.getByLabel("输入消息");
  await input.fill("SYNTHETIC first uncertain turn");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect.poll(()=>Boolean(state.messageRoute)).toBe(true);
  await input.fill("SYNTHETIC must not auto-send after UNKNOWN");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect(page.getByText("等前一条回复后再发送；现在还没有送出。",{exact:true})).toBeVisible();
  const firstBody=state.messageRoute!.request().postDataJSON();
  await state.messageRoute!.fulfill({status:200,json:envelope(state,{receipt_id:firstBody.client_request_id,
    state:"UNKNOWN",dispatch_happened:true,result:{}})});
  await expect(page.getByRole("button",{name:"核验这条回执"})).toBeVisible();
  await expect(page.getByText("等前一条回复后再发送；现在还没有送出。",{exact:true})).toHaveCount(0);
  await expect.poll(()=>state.messageBodies).toHaveLength(1);
  expect(state.messageBodies?.map(body=>body.text)).toEqual(["SYNTHETIC first uncertain turn"]);
  expect(state.messageRoutes).toHaveLength(1);
});

test("SYNTHETIC local chat inbox expires unsent bodies while the original request is pending",async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:true};
  await page.clock.install();
  await open(page,"chat");
  const input=page.getByLabel("输入消息");
  await input.fill("SYNTHETIC active request stays pending");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect.poll(()=>Boolean(state.messageRoute)).toBe(true);
  await input.fill("SYNTHETIC expired secret must disappear");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect(page.getByRole("button",{name:"取消这条待发消息"})).toBeVisible();
  await page.clock.fastForward(5_000);
  await input.fill("SYNTHETIC later body has its own deadline");
  await page.getByRole("button",{name:"发送",exact:true}).click();
  await expect(page.getByRole("button",{name:"取消这条待发消息"})).toHaveCount(2);
  await page.clock.fastForward(20*60_000-5_000+1);
  await expect(page.getByRole("button",{name:"取消这条待发消息"})).toHaveCount(1);
  await expect(page.locator(".live-turn").filter({hasText:"SYNTHETIC expired secret must disappear"})).toHaveCount(0);
  await expect(page.locator(".live-turn").filter({hasText:"SYNTHETIC later body has its own deadline"})).toHaveCount(1);
  await page.clock.fastForward(5_000);
  await expect(page.getByRole("button",{name:"取消这条待发消息"})).toHaveCount(0);
  await expect(page.locator(".live-turn").filter({hasText:"SYNTHETIC later body has its own deadline"})).toHaveCount(0);
  expect(state.messageBodies).toHaveLength(1);
  const body=state.messageRoute!.request().postDataJSON();
  await state.messageRoute!.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,
    state:"VERIFIED",dispatch_happened:true,result:{text:"SYNTHETIC active reply survives expiry"}})});
  await expect(page.getByText("SYNTHETIC active reply survives expiry",{exact:true})).toBeVisible();
  expect(state.messageBodies).toHaveLength(1);
});

test("SYNTHETIC long reply feedback binds full Unicode response without reposting its body",async({page})=>{
  const state=await installMock(page);
  const reply='🌙'.repeat(3000);
  state.capabilities={conversation_history:true,conversation_feedback:true,long_reply_feedback:true};
  state.history={items:[{exchange_record_id:'long-feedback-exchange',user_text:'SYNTHETIC long discussion',
    reply_text:reply,created_at_us:1793026800000000}]};
  let posts=0,checks=0,id='';
  await page.route(`**${API}conversation/feedback`,async route=>{
    posts++;const body=route.request().postDataJSON();id=body.idempotency_key;
    expect(body.response_sha256).toBe(createHash('sha256').update(reply,'utf8').digest('hex'));
    expect(body.sample.candidate_response).toBe('DEPENDENT_RECORD_BODY');
    expect(body.sample.reason_tags).toEqual(['TOO_VERBOSE']);
    expect(body.exchange_record_id).toBe('long-feedback-exchange');
    expect(JSON.stringify(body)).not.toContain(reply);
    await route.fulfill({status:200,json:envelope(state,{receipt_id:id,state:'UNKNOWN',dispatch_happened:true,result:{}})});
  });
  await page.route(`**${API}receipts/*`,async route=>{
    checks++;expect(route.request().url()).toContain(id);
    await route.fulfill({status:200,json:envelope(state,{receipt_id:id,state:'VERIFIED',dispatch_happened:true,
      result:{state:'EXPLICIT_FEEDBACK_SAVED',delivery_proven:false}})});
  });
  await open(page,'chat');
  await page.getByRole('button',{name:'评价这条回复'}).click();
  await page.getByRole('button',{name:'保存：有点啰嗦'}).click();
  await expect(page.getByText('保存结果待核验，不会重复提交',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'核验这条评价'}).click();
  await expect(page.getByText('评价已保存',{exact:true})).toBeVisible();
  expect(posts).toBe(1);expect(checks).toBe(1);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain(reply);
});


test('SYNTHETIC provider presets: both editors fill known endpoints and manual regions stay explicit',async({page})=>{
  const state=await installMock(page);state.capabilities={provider_configuration_write:true};
  await open(page,'models');const setup=page.locator('.next-setup');
  await expect(setup.getByRole('heading',{name:'选择适合的认知模型',exact:true})).toBeVisible();
  const options=await setup.getByRole('combobox',{name:'服务商',exact:true}).locator('option').evaluateAll(
    rows=>rows.map(row=>(row as HTMLOptionElement).value));
  expect(options).toContain('qwen');expect(options).toContain('groq');
  expect(options).not.toContain('gemini');expect(options).not.toContain('ollama');
  await page.getByRole('button',{name:'添加供应商草稿',exact:true}).click();
  const advanced=page.getByLabel('供应商配置草稿',{exact:true});
  for(const [id,url] of [['openai','https://api.openai.com/v1'],['anthropic','https://api.anthropic.com/v1'],
      ['deepseek','https://api.deepseek.com']]){
    await setup.getByRole('combobox',{name:'服务商',exact:true}).selectOption(id);
    await advanced.getByRole('combobox',{name:'供应商预设',exact:true}).selectOption(id);
    await expect(setup.getByLabel('API 地址',{exact:true})).toBeHidden();
    await setup.getByText('修改 API 地址',{exact:true}).click();
    await expect(setup.getByLabel('API 地址',{exact:true})).toHaveValue(url);
    await expect(advanced.getByLabel('已确认的 Base URL',{exact:true})).toHaveValue(url);
  }
  await setup.getByRole('button',{name:'使用 DeepSeek Flash',exact:true}).click();
  await expect(setup.getByLabel('模型名称',{exact:true})).toHaveValue('deepseek-flash');
  await setup.getByLabel('API 地址',{exact:true}).fill('https://custom.example/v1');
  await expect(setup.getByLabel('API 地址',{exact:true})).toHaveValue('https://custom.example/v1');
  await setup.getByRole('combobox',{name:'服务商',exact:true}).selectOption('qwen');
  await expect(setup.getByLabel('API 地址',{exact:true})).toBeEmpty();
  await expect(setup.getByLabel('模型名称',{exact:true})).toBeEmpty();
  await setup.getByLabel('模型名称',{exact:true}).fill('synthetic.region-model');
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  expect(state.requests.filter(r=>r.method!=='GET')).toHaveLength(0);
  await advanced.getByRole('combobox',{name:'供应商预设',exact:true}).selectOption('qwen');
  await expect(advanced.getByLabel('已确认的 Base URL',{exact:true})).toBeEmpty();
  await noHorizontalOverflow(page);
});


test("Mobile advanced provider preset switches drop the previous saved target", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {provider_configuration_write: true};
  const savedId = "provider.saved";
  const savedAddress = "https://saved-provider.invalid/v1";
  const draftAddress = "https://unsaved-provider.invalid/v1";
  const savedSettings = {
    ...providerSettings,
    providers: [{...providerSettings.providers[0], provider_profile_id: savedId, base_url: savedAddress}],
    models: [{...providerSettings.models[0], provider_profile_id: savedId}],
  };
  await page.route(`**${API}views/settings`, route => route.fulfill({json: envelope(state, {
    ...viewData(state, "settings"), provider_settings: savedSettings,
  })}));
  await page.setViewportSize({width: 390, height: 480});
  await open(page, "models");
  await page.getByRole("button", {name: "添加供应商草稿", exact: true}).click();
  const form = page.getByRole("region", {name: "供应商配置草稿", exact: true});
  const preset = form.getByRole("combobox", {name: "供应商预设", exact: true});
  const address = form.getByLabel("已确认的 Base URL", {exact: true});
  const model = form.getByLabel("远端 Model ID", {exact: true});
  const providerId = form.getByLabel("供应商配置 ID", {exact: true});
  const modelId = form.getByLabel("模型配置 ID", {exact: true});
  const register = form.getByRole("button", {name: "注册模型配置", exact: true});
  await preset.selectOption("deepseek");
  await address.fill(draftAddress);
  await model.fill("synthetic.unsaved-model");
  await providerId.fill(savedId);
  await modelId.fill("model.draft");
  await expect(address).toHaveValue(savedAddress);
  await expect(register).toBeEnabled();

  await preset.selectOption("anthropic");
  await expect.soft(address).toHaveValue("https://api.anthropic.com/v1");
  await expect.soft(providerId).toBeEmpty();
  await expect.soft(modelId).toBeEmpty();
  await expect.soft(register).toBeDisabled();
  await expect.soft(form).toContainText("切换预设会清空未保存的表单和配置 ID");

  await preset.selectOption("deepseek");
  await expect.soft(address).toHaveValue("https://api.deepseek.com");
  await expect(model).not.toHaveValue("synthetic.unsaved-model");
  await expect(register).toBeDisabled();
  await providerId.fill(savedId);
  await expect(address).toHaveValue(savedAddress);
  expect(state.requests.filter(request => request.method !== "GET")).toEqual([]);
});

for (const scenario of ['SAVED','LOST_ACK','REJECTED','ANTHROPIC','QWEN'] as const) test(`SYNTHETIC model setup: numeric UUID ${scenario}`, async ({page}) => {
  const lostAck=scenario==='LOST_ACK';
  const rejected=scenario==='REJECTED';
  const state=await installMock(page);
  state.capabilities={provider_configuration_write:true};
  await page.addInitScript(()=>{
    let next=0;
    crypto.randomUUID=()=>`01234567-89ab-4cde-8fab-${String(++next).padStart(12,'0')}` as `${string}-${string}-${string}-${string}-${string}`;
  });
  const saved=structuredClone(providerSettings);
  let configRevision=providerSettings.revision;
  const commands:Record<string,unknown>[]=[];
  let requestId='';let receiptReads=0;
  await page.route(`**${API}views/settings`,route=>route.fulfill({status:200,json:envelope(state,
    {...viewData(state,'settings'),provider_settings:{...saved,revision:configRevision}})}));
  await page.route(`**${API}providers/commands`,async route=>{
    const body=route.request().postDataJSON();
    commands.push(body.command);requestId=body.client_request_id;
    expect(body.command.expected_revision).toBe(configRevision);
    if(rejected)return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,
      state:'REJECTED',dispatch_happened:false,error:'PROVIDER_CONFIG_REVISION_CONFLICT'})});
    if(body.command.provider)saved.providers.push({...body.command.provider,revision:1,secret_state:'MISSING'});
    if(body.command.model)saved.models.push(body.command.model);
    configRevision++;state.revision++;
    if(lostAck)return route.abort('failed');
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{configuration_revision:configRevision}})});
  });
  await page.route(`**${API}receipts/*`,route=>{
    receiptReads++;
    return route.fulfill({status:200,json:envelope(state,
      {receipt_id:requestId,state:'VERIFIED',dispatch_happened:true,result:{configuration_revision:configRevision}})});
  });
  await open(page,'models');
  const setup=page.locator('.next-setup');
  if(scenario==='ANTHROPIC'){
    await setup.getByRole('combobox',{name:'服务商',exact:true}).selectOption({label:'Anthropic'});
    await setup.getByText('修改 API 地址',{exact:true}).click();
    await expect(setup.getByLabel('API 地址',{exact:true})).toHaveValue('https://api.anthropic.com/v1');
    await setup.getByLabel('模型名称',{exact:true}).fill('synthetic-native-model');
  }
  if(scenario==='QWEN'){
    await setup.getByRole('combobox',{name:'服务商',exact:true}).selectOption('qwen');
    await setup.getByLabel('API 地址',{exact:true}).fill('https://regional.example/v1');
    await setup.getByLabel('模型名称',{exact:true}).fill('synthetic.region-model');
  }
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  if(rejected){
    await expect(page.getByText('最近操作 · 未执行',{exact:true})).toBeVisible();
    expect(commands).toHaveLength(1);expect(configRevision).toBe(providerSettings.revision);expect(receiptReads).toBe(0);
    await expect(page.getByText('最近操作 · 待确认',{exact:true})).toHaveCount(0);
  }else if(lostAck){
    await expect(page.getByText('最近操作 · 待确认',{exact:true})).toBeVisible();
    await expect.poll(()=>commands.length).toBe(1);
    await page.getByText('最近操作 · 待确认',{exact:true}).click();
    await page.getByRole('button',{name:'核验当前回执',exact:true}).click();
    await expect(page.getByText('最近操作 · 已完成',{exact:true})).toBeVisible();
    expect(commands).toHaveLength(1);expect(receiptReads).toBe(1);
  }else{
    await expect(setup).toContainText('供应商与模型已保存');
    expect(commands).toHaveLength(2);
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
    const provider=commands[0].provider as Record<string,unknown>;
    const model=commands[1].model as Record<string,unknown>;
    expect(provider.provider_profile_id).toMatch(/^provider\.[a-z][a-z0-9._-]+$/);
    expect(model.model_profile_id).toMatch(/^model\.[a-z][a-z0-9._-]+$/);
    expect(model.provider_profile_id).toBe(provider.provider_profile_id);
    expect(provider.default_timeout_ms).toBe(120000);
    expect(model.remote_model_id).toBe(scenario==='ANTHROPIC'?'synthetic-native-model':scenario==='QWEN'?'synthetic.region-model':'deepseek-chat');
    expect(provider.protocol).toBe(scenario==='ANTHROPIC'?'ANTHROPIC':'OPENAI_COMPATIBLE_CHAT');
    if(scenario==='QWEN')expect(provider.base_url).toBe('https://regional.example/v1');
  }
  expect(commands.some(c=>c.operation==='SET_CAPABILITY_ROUTE')).toBe(false);
  expect(state.requests.some(r=>r.path==='providers/credentials/bind'||r.path==='providers/models')).toBe(false);
  await noHorizontalOverflow(page);
});

for(const scenario of ['catalog','catalog-auth','lost-bind','host-blocked','preflight','preflight-offline','preflight-stale-revision','preflight-confirm-conflict','pagination','draft-navigation'] as const) test(`SYNTHETIC native staged setup: ${scenario}`,async({page})=>{
  const state=await installMock(page);
  state.capabilities={provider_configuration_write:true,native_secret_binding:true,
    durable_provider_binding:true,provider_model_discovery:scenario!=='lost-bind',
    provider_runtime_configuration:scenario==='host-blocked'};
  if (scenario.startsWith('preflight')) {
    state.capabilities.provider_candidate_readiness = scenario !== 'preflight-offline';
  }
  const saved=structuredClone(providerSettings);let revision=saved.revision,available=false,binds=0,catalogReads=0;
  let hostAuthorized=false,runtimeWrites=0;
  let preflightReady=scenario==='preflight-stale-revision'||scenario==='preflight-confirm-conflict',preflights=0;
  let releasePreflight!: () => void;
  const delayedPreflight = new Promise<void>(resolve => { releasePreflight = resolve; });
  const commands:Record<string,unknown>[]=[];
  await page.addInitScript(({subject,loseBind})=>{
    const w=window as unknown as Record<string,any>;
    w.androidBridge={};
    w.Capacitor={PluginHeaders:[{name:'NanaHost',methods:['status','launchRoute','call','bindProviderCredential'].map(name=>({name,rtype:'promise'}))}],
      nativePromise:async (_plugin:string,method:string,options:any)=>{
        if(method==='status')return {paired:true,subject_id:subject};
        if(method==='launchRoute')return {page:'models'};
        if(method==='bindProviderCredential'){
          const response=await fetch('/synthetic-bind',{method:'POST'});
          if(loseBind)throw new Error('NETWORK_OR_EXECUTION_UNKNOWN');
          return response.json();
        }
        const op=options.operation;
        const path=op==='bootstrap'?'bootstrap':op==='view'?'views/'+options.data.page:
          op==='providers.credentials'?'providers/credentials':op==='providers.command'?'providers/commands':
          op==='providers.models'?'providers/models?'+new URLSearchParams(options.data).toString():
          op==='providers.candidate-readiness'?'providers/candidate-readiness?'+new URLSearchParams(options.data).toString():
          op==='providers.runtime'||op==='providers.runtime.status'?'providers/runtime':'';
        if(!path)throw new Error('CAPABILITY_UNAVAILABLE');
        const response=await fetch('/api/nana-space/v2/'+path,op==='providers.command'||op==='providers.runtime'
          ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(options.data)} : {});
        if(!response.ok)throw new Error((await response.json()).code || 'REQUEST_REJECTED');
        return response.json();
      }};
  },{subject:SUBJECT,loseBind:scenario==='lost-bind'});
  await page.route('**/synthetic-bind',route=>{
    binds++;return route.fulfill({status:200,json:envelope(state,{state:'BOUND_IN_HOST_VAULT'})});
  });
  await page.route(`**${API}providers/candidate-readiness?*`,async route=>{
    preflights++;
    const query=new URL(route.request().url()).searchParams;
    const candidate={provider_profile_id:saved.providers.at(-1)!.provider_profile_id,
      model_profile_id:saved.models.at(-1)!.model_profile_id,configuration_revision:revision};
    expect(query.get('provider_profile_id')).toBe(candidate.provider_profile_id);
    expect(query.get('model_profile_id')).toBe(candidate.model_profile_id);
    expect(query.get('configuration_revision')).toBe(String(revision));
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
    const response = envelope(state,{candidate,configuration_revision:revision,
      network_calls:0,dispatch_happened:false,state:preflightReady?'READY_LOCAL_GATES':'PROVIDER_DAILY_BUDGET',
      ...(preflightReady?{route:{...candidate,config_revision:revision,selection:'EXACT_MODEL'}}:{})});
    if(scenario==='preflight-stale-revision') await delayedPreflight;
    return route.fulfill({status:200,json:response});
  });
  await page.route(`**${API}providers/models?*`,route=>{
    catalogReads++;
    expect(binds).toBe(1);
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER']);
    if(scenario==='catalog-auth')return route.fulfill({status:502,json:{code:'PROVIDER_CATALOG_AUTH'}});
    if(scenario==='host-blocked' && !hostAuthorized)
      return route.fulfill({status:403,json:{code:'PROVIDER_HOST_NOT_AUTHORIZED'}});
    const provider=saved.providers.find(p=>p.provider_profile_id.startsWith('provider.next-'))!;
    if(scenario==='pagination'){
      const afterId=new URL(route.request().url()).searchParams.get('after_id');
      expect(afterId).toBe(catalogReads===1?null:'fixture.discovered');
      const pageData=catalogReads===1 ? {models:['fixture.discovered'],truncated:true,next_after_id:'fixture.discovered',retry_after_ms:1500}
        : catalogReads===2 ? {models:['fixture.wrong-page'],truncated:false}
        : {models:['fixture.discovered','fixture.later'],truncated:false,continued_after_id:afterId};
      return route.fulfill({status:200,json:envelope(state,{provider_profile_id:provider.provider_profile_id,
        profile_revision:1,qualification:'NOT_ESTABLISHED',inference_calls:0,...pageData})});
    }
    return route.fulfill({status:200,json:envelope(state,{provider_profile_id:provider.provider_profile_id,
      profile_revision:1,models:['fixture.discovered'],truncated:false,qualification:'NOT_ESTABLISHED',inference_calls:0})});
  });
  await page.route(`**${API}providers/runtime`,route=>{
    if(route.request().method()==='POST'){
      const body=route.request().postDataJSON();
      expect(body).toMatchObject({consent:true,configuration_revision:3,
        provider_profile_id:saved.providers.at(-1)!.provider_profile_id});
      runtimeWrites++;hostAuthorized=true;state.revision++;
      return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,
        state:'VERIFIED',dispatch_happened:true,result:{runtime_applied:false,restart_required:true,network_calls:0}})});
    }
    return route.fulfill({status:200,json:envelope(state,{configuration_revision:hostAuthorized?4:3,
      can_configure:true,provider_hosts:hostAuthorized?['api.deepseek.com']:[],
      profiles:saved.providers.map(p=>({...p,profile_revision:p.revision,host:new URL(p.base_url).hostname,
        per_call_reserved_cost_micro:1000}))})});
  });
  await page.route(`**${API}views/settings`,route=>route.fulfill({status:200,json:{
    ...envelope(state,{...viewData(state,'settings'),provider_settings:{...saved,revision}}),
    ...(scenario==='preflight'?{coverage:'NO_DATA'}:{})}}));
  await page.route(`**${API}providers/credentials`,route=>route.fulfill({status:200,json:envelope(state,{
    configuration_revision:revision,vault:{configured:true,storage:'HOST_LOCAL_AES_256_GCM',revision:7},
    profiles:saved.providers.filter(p=>p.provider_profile_id.startsWith('provider.next-')).map(p=>({
      provider_profile_id:p.provider_profile_id,profile_revision:1,enabled:true,secret_state:available?'AVAILABLE':'MISSING'}))})}));
  await page.route(`**${API}providers/commands`,route=>{
    const body=route.request().postDataJSON();commands.push(body.command);
    if(scenario==='preflight-confirm-conflict' && body.command.operation==='SET_CAPABILITY_ROUTE'){
      expect(body.command.expected_revision).toBe(revision);
      revision++;state.revision++;
      return route.fulfill({status:409,json:{code:'REVISION_CONFLICT'}});
    }
    if(body.command.provider)saved.providers.push({...body.command.provider,revision:1,secret_state:'MISSING'});
    if(body.command.model)saved.models.push(body.command.model);
    revision++;state.revision++;
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',dispatch_happened:true})});
  });
  await open(page,'models');const setup=page.locator('.next-setup');
  await expect(setup.getByLabel('模型名称',{exact:true})).toHaveCount(0);
  if (scenario === 'draft-navigation')
    await setup.getByRole('combobox', {name: '服务商', exact: true}).selectOption('openai');
  await setup.getByRole('button',{name:'继续，绑定 API Key'}).click();
  if(scenario==='lost-bind'){
    const recover=setup.getByRole('button',{name:'核验现有凭据并继续'});
    await expect(recover).toBeVisible();expect(binds).toBe(1);expect(commands).toHaveLength(1);
    await recover.click();await expect(recover).toBeEnabled();
    expect(binds).toBe(1);expect(commands).toHaveLength(1);
    available=true;await recover.click();
  }
  await expect(setup.getByLabel('模型名称',{exact:true})).toBeEnabled();
  expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER']);
  if (scenario === 'draft-navigation') {
    const catalog = setup.getByRole('combobox', {name: '服务商模型目录', exact: true});
    await catalog.selectOption('fixture.discovered');
    await go(page, 'chat');
    await expect(setup).toHaveCount(0);
    await go(page, 'models', 'settings');
    await expect(setup.getByLabel('模型名称', {exact: true})).toHaveValue('fixture.discovered');
    await expect(catalog).toHaveValue('fixture.discovered');
    expect(commands.map(command => command.operation)).toEqual(['UPSERT_PROVIDER']);
    expect(binds).toBe(1);
    expect(catalogReads).toBe(1);
  }
  if(scenario==='host-blocked'){
    const runtime=page.getByRole('region',{name:'模型运行预算'});
    await setup.getByRole('button',{name:'前往授权此服务商',exact:true}).click();
    await expect(runtime).toBeFocused();
    await expect(runtime.getByLabel('连接服务商')).toHaveValue(saved.providers.at(-1)!.provider_profile_id);
    const save=runtime.getByRole('button',{name:'保存运行预算',exact:true});
    await expect(save).toBeDisabled();
    expect(runtimeWrites).toBe(0);
    await runtime.getByRole('checkbox',{name:/我允许向 api\.deepseek\.com/}).check();
    await save.click();
    await expect.poll(()=>runtimeWrites).toBe(1);
    await runtime.getByRole('button',{name:'返回模型向导',exact:true}).click();
    await expect(setup).toBeFocused();
    expect(catalogReads).toBe(1);
    await setup.getByRole('button',{name:'检查模型目录连接',exact:true}).click();
    await expect(setup.getByRole('status')).toContainText('目录连接成功');
  }
  if(scenario==='pagination'){
    const next=setup.getByRole('button',{name:'读取下一页模型',exact:true});
    const catalog=setup.getByRole('combobox',{name:'服务商模型目录',exact:true});
    await catalog.selectOption('fixture.discovered');
    await expect(next).toBeDisabled();
    await expect(setup.getByRole('status')).toContainText('已读取部分模型');
    await next.click();
    await expect(setup.getByRole('status')).toContainText('已读取的模型仍可选');
    await expect(catalog).toHaveValue('fixture.discovered');
    await expect(catalog.locator('option[value="fixture.wrong-page"]')).toHaveCount(0);
    await next.click();
    await expect(next).toHaveCount(0);
    await expect(catalog.locator('option[value="fixture.discovered"]')).toHaveCount(1);
    await catalog.selectOption('fixture.later');
    await setup.getByRole('button',{name:'保存并设为对话模型',exact:true}).click();
    await expect(setup.getByRole('status')).toContainText('模型和路由已保存');
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL','SET_CAPABILITY_ROUTE']);
    expect(commands[1].model).toMatchObject({remote_model_id:'fixture.later'});
  }
  if(scenario==='preflight-confirm-conflict'){
    await setup.getByRole('combobox',{name:'服务商模型目录',exact:true}).selectOption('fixture.discovered');
    await setup.getByRole('button',{name:'保存候选并预检',exact:true}).click();
    await setup.getByRole('button',{name:'设为默认对话模型',exact:true}).click();
    await expect(setup.getByRole('status')).toContainText('本次未切换默认模型');
    await expect(setup.getByRole('button',{name:'重新预检候选',exact:true})).toBeEnabled();
    await expect(page.getByRole('region',{name:'对话模型运行状态'})).toContainText('已保存的默认模型：fixture-text');
    await expect(page.getByRole('region',{name:'待核验宿主操作'})).toHaveCount(0);
    expect(commands.map(command=>command.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL','SET_CAPABILITY_ROUTE']);
    expect(preflights).toBe(2);
    return;
  }
  if(scenario==='preflight-stale-revision'){
    await setup.getByRole('combobox',{name:'服务商模型目录',exact:true}).selectOption('fixture.discovered');
    await setup.getByRole('button',{name:'保存候选并预检',exact:true}).click();
    try {
      await expect.poll(() => preflights).toBe(1);
      await expect(setup.getByRole('status')).toContainText('正在查看候选模型的授权和预算');
      // Another authorized client edits the same saved model before its older preflight returns.
      saved.models.at(-1)!.remote_model_id = 'fixture.replaced';
      revision++; state.revision++;
    } finally {
      releasePreflight();
    }
    await expect(setup.getByRole('status')).toContainText('这次预检结果已失效');
    await expect(setup.getByRole('button',{name:'设为默认对话模型',exact:true})).toHaveCount(0);
    await expect(setup.getByRole('button',{name:'重新预检候选',exact:true})).toBeEnabled();
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
    expect(binds).toBe(1);
    expect(catalogReads).toBe(1);
    return;
  }
  if(scenario==='preflight'||scenario==='preflight-offline'){
    await setup.getByRole('combobox',{name:'服务商模型目录',exact:true}).selectOption('fixture.discovered');
    if (scenario==='preflight-offline') {
      await setup.getByRole('button',{name:'保存候选，等待预检',exact:true}).click();
      await expect(setup.getByRole('status')).toContainText('当前默认模型保持不变');
      expect(preflights).toBe(0);
      expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
      state.capabilities.provider_candidate_readiness=true;
      await setup.getByRole('button',{name:'重新预检候选',exact:true}).click();
    } else {
      await setup.getByRole('button',{name:'保存候选并预检',exact:true}).click();
    }
    await expect(setup.getByRole('status')).toContainText('今日调用额度已用完');
    expect(preflights).toBe(1);
    if (scenario === 'preflight') {
      await go(page, 'chat');
      await expect(setup).toHaveCount(0);
      await go(page, 'models', 'settings');
      await expect(setup.getByRole('status')).toContainText('今日调用额度已用完');
      await expect(setup.getByRole('status')).toContainText('当前默认模型保持不变');
      await expect(setup.getByRole('button', {name: '重新预检候选', exact: true})).toBeEnabled();
      expect(preflights).toBe(1);
      expect(commands.map(c => c.operation)).toEqual(['UPSERT_PROVIDER', 'UPSERT_MODEL']);
    }
    preflightReady=true;
    await setup.getByRole('button',{name:'重新预检候选',exact:true}).click();
    await expect(setup.getByRole('status')).toContainText('真实生成仍待确认');
    expect(preflights).toBe(2);
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
    await setup.getByRole('button',{name:'设为默认对话模型',exact:true}).click();
    await expect(setup.getByRole('status')).toContainText('模型和路由已保存');
    expect(preflights).toBe(3);
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL','SET_CAPABILITY_ROUTE']);
  }else if(scenario==='catalog'||scenario==='host-blocked'||scenario==='draft-navigation'){
    if (scenario !== 'draft-navigation')
      await setup.getByRole('combobox',{name:'服务商模型目录',exact:true}).selectOption('fixture.discovered');
    await setup.getByRole('button',{name:'保存并设为对话模型',exact:true}).click();
    await expect(setup).toContainText('模型和路由已保存');
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL','SET_CAPABILITY_ROUTE']);
    expect(commands[1].model).toMatchObject({remote_model_id:'fixture.discovered'});
    if (scenario === 'draft-navigation') {
      const savedModels = structuredClone(saved.models);
      await setup.getByRole('button', {name: '新建另一组配置', exact: true}).click();
      await expect(setup.getByRole('button', {name: '继续，绑定 API Key', exact: true})).toBeEnabled();
      await expect(setup.getByRole('combobox', {name: '服务商模型目录', exact: true})).toHaveCount(0);
      await expect(setup.getByRole('combobox', {name: '服务商', exact: true})).toHaveValue('deepseek');
      await expect(setup.getByRole('status')).toBeHidden();
      await setup.getByRole('combobox', {name: '服务商', exact: true}).selectOption('compatible');
      await setup.getByLabel('API 地址', {exact: true}).fill('https://new-fixture.example/v1');
      expect(saved.models).toEqual(savedModels);
      expect(commands.map(c => c.operation)).toEqual(['UPSERT_PROVIDER', 'UPSERT_MODEL', 'SET_CAPABILITY_ROUTE']);
    }
  }else if(scenario!=='pagination'){
    await setup.getByLabel('模型名称',{exact:true}).fill('fixture.manual');
    await setup.getByRole('button',{name:'保存模型，保留当前默认',exact:true}).click();
    await expect(setup.getByRole('status')).toHaveText('供应商与模型已保存。当前默认模型保持不变。');
    expect(commands.map(c=>c.operation)).toEqual(['UPSERT_PROVIDER','UPSERT_MODEL']);
  }
  expect(binds).toBe(1);
  expect(catalogReads).toBe(scenario==='lost-bind'?0:scenario==='host-blocked'?2:scenario==='pagination'?3:1);
  await noHorizontalOverflow(page);
});

test("Saved model activation keeps a failed recheck visible beside the candidate", async ({page}) => {
  const state = await installMock(page);
  state.loggedIn = false;
  state.capabilities = {provider_configuration_write: true, provider_candidate_readiness: true};
  const saved = structuredClone(providerSettings);
  const fallback = {...saved.models[0], model_profile_id: "model.fallback", remote_model_id: "fixture-fallback"};
  saved.models.push(fallback);
  saved.routes[0].fallback_model_profile_ids = [fallback.model_profile_id];
  const currentModel = () => saved.models.find(model => model.model_profile_id === saved.routes[0].primary_model_profile_id)!;
  const refreshProviderStatus = () => {
    state.providerStatus = {readiness: {state: "READY_LOCAL_GATES", route: {
      operation: "COGNITION", model_profile_id: currentModel().model_profile_id, remote_model_id: currentModel().remote_model_id,
    }}};
  };
  refreshProviderStatus();
  let reads = 0, allowReady = true, chatPosts = 0;
  const writes: Record<string, unknown>[] = [];
  const candidate = () => saved.models.find(model => model.remote_model_id === "fixture-saved")!;
  await page.route(`**${API}session`, route => {
    if (route.request().method() !== "POST") return route.fallback();
    state.loggedIn = true;
    return route.fulfill({status: 200, json: envelope(state, {csrf: "TEST_ONLY_NOT_SECRET_CSRF_BOUNDARY_00000000"})});
  });
  await page.route(`**${API}views/settings`, route => route.fulfill({status: 200, json: envelope(state,
    {...viewData(state, "settings"), provider_settings: saved})}));
  await page.route(`**${API}providers/candidate-readiness?*`, route => {
    reads++;
    const query = new URL(route.request().url()).searchParams;
    const bound = {provider_profile_id: candidate().provider_profile_id, model_profile_id: candidate().model_profile_id,
      configuration_revision: saved.revision};
    expect(Object.fromEntries(query)).toEqual({...bound, configuration_revision: String(saved.revision)});
    return route.fulfill({status: 200, json: envelope(state, {candidate: bound, configuration_revision: saved.revision,
      network_calls: 0, dispatch_happened: false, state: allowReady ? "READY_LOCAL_GATES" : "PROVIDER_DAILY_BUDGET",
      ...(allowReady ? {route: {...bound, config_revision: saved.revision, selection: "EXACT_MODEL"}} : {})})});
  });
  await page.route(`**${API}providers/commands`, route => {
    const body = route.request().postDataJSON();
    const command = body.command;
    writes.push(command);
    expect(command.expected_revision).toBe(saved.revision);
    if (command.provider) saved.providers.push({...command.provider, revision: 1, secret_state: "MISSING"});
    if (command.model) saved.models.push(command.model);
    if (command.route) saved.routes[0].primary_model_profile_id = command.route.primary_model_profile_id;
    saved.revision++;
    state.revision++;
    refreshProviderStatus();
    return route.fulfill({status: 200, json: envelope(state, {receipt_id: body.client_request_id, state: "VERIFIED",
      dispatch_happened: true, result: {configuration_revision: saved.revision}})});
  });
  await page.route(`**${API}messages`, route => {
    chatPosts++;
    const body = route.request().postDataJSON();
    return route.fulfill({status: 200, json: envelope(state, {receipt_id: body.client_request_id, state: "VERIFIED",
      dispatch_happened: true, result: {text: "SYNTHETIC 模型切换后的回复", render_state: "UNVERIFIED_MODEL_WORDING",
        route: {returned_model_id: currentModel().remote_model_id}}})});
  });

  await page.goto("/index.html?source=live#models");
  await page.getByLabel("Subject ID", {exact: true}).fill(SUBJECT);
  await page.getByLabel("会话口令", {exact: true}).fill("synthetic-login-password");
  await page.getByRole("button", {name: "安全连接", exact: true}).click();
  const wizard = page.getByRole("region", {name: "模型配置向导"});
  await wizard.getByRole("combobox", {name: "服务商", exact: true}).selectOption("anthropic");
  await wizard.getByLabel("模型名称", {exact: true}).fill("fixture-saved");
  await wizard.getByRole("button", {name: "保存模型配置", exact: true}).click();
  await expect(wizard.getByRole("status")).toContainText("供应商与模型已保存");
  expect(writes.map(command => command.operation)).toEqual(["UPSERT_PROVIDER", "UPSERT_MODEL"]);
  const status = page.getByRole("region", {name: "对话模型运行状态"});
  await expect(status).toContainText("已保存的默认模型：fixture-text");

  const card = page.locator(".v3-provider-list > section").filter({has: page.getByRole("heading", {name: "fixture-saved", exact: true})});
  const activate = card.getByRole("button", {name: "设为默认对话模型", exact: true});
  const openLibrary = () => page.getByRole("button", {name: "模型库", exact: true}).click();
  const preflight = () => card.getByRole("button", {name: "预检为默认对话模型", exact: true}).click();
  await openLibrary();
  await preflight();
  await expect(activate).toBeVisible();
  await page.reload();
  await openLibrary();
  await expect(activate).toHaveCount(0);
  await preflight();
  await expect(activate).toBeVisible();

  allowReady = false;
  await activate.click();
  await expect(page.getByText("今日调用额度已用完", {exact: true})).toBeVisible();
  await expect(card.getByRole("status")).toContainText("今日调用额度已用完", {timeout: 2000});
  await expect(card.getByRole("status")).toContainText("本次未提交切换");
  await expect(activate).toHaveCount(0);
  expect(writes).toHaveLength(2);
  expect(saved.routes[0].primary_model_profile_id).toBe("a-text");
  await expect(status).toContainText("Core 检查的模型：fixture-text");

  allowReady = true;
  await card.getByRole("button", {name: "重新预检", exact: true}).click();
  await expect(activate).toBeVisible();
  await activate.click();
  await expect(card.getByText("已保存为默认对话模型", {exact: true})).toBeVisible();
  expect(writes).toHaveLength(3);
  expect(writes[2]).toMatchObject({operation: "SET_CAPABILITY_ROUTE", route: {
    primary_model_profile_id: candidate().model_profile_id, fallback_model_profile_ids: [fallback.model_profile_id],
  }});
  expect(reads).toBe(5);
  await expect(status).toContainText("Core 检查的模型：fixture-saved");
  await go(page, "chat");
  await page.getByRole("textbox", {name: "输入消息", exact: true}).fill("SYNTHETIC 查看回复用模");
  await page.getByRole("button", {name: "发送", exact: true}).click();
  await expect(page.getByRole("log", {name: "当前会话"})).toContainText("SYNTHETIC 模型切换后的回复");
  await page.getByRole("button", {name: "回复用模", exact: true}).click();
  await expect(page.getByRole("status").filter({hasText: "最近一条回复使用 fixture-saved。下一条由服务器选择。"})).toBeVisible();
  expect(chatPosts).toBe(1);
});

test("Reply model notice distinguishes returned model from unreported usage", async ({page}) => {
  const state = await installMock(page);
  state.providerStatus = {readiness: {state: "READY_LOCAL_GATES",
    route: {operation: "COGNITION", model_profile_id: "runtime-fallback", remote_model_id: "fixture-checked", selection: "FALLBACK"},
    budget: {calls_last_day: 3, limits: {calls_per_day: 8}}}};
  await open(page, "models");
  const status = page.getByRole("region", {name: "对话模型运行状态", exact: true});
  await expect(status).toContainText("已保存的默认模型：fixture-text");
  await expect(status).toContainText("Core 检查的模型：fixture-checked（备用）");
  await expect(status).toContainText("过去 24 小时预算占用 3 / 8 次");

  let posts = 0;
  await page.route(`**${API}messages`, async route => {
    posts++;
    const body = route.request().postDataJSON();
    return route.fulfill({status: 200, json: envelope(state, {
      receipt_id: body.idempotency_key, operation: "MESSAGE", state: "VERIFIED", dispatch_happened: true,
      result: {text: "SYNTHETIC 原消息回执回复", render_state: "UNVERIFIED_MODEL_WORDING",
        route: {remote_model_id: "fixture-checked", returned_model_id: "fixture-answered", selection: "FALLBACK",
          effective: {cost_ceiling: 7623, context_limit: 16384, output_limit: 2048}}},
    })});
  });
  await go(page, "chat");
  await page.getByRole("textbox", {name: "输入消息", exact: true}).fill("SYNTHETIC 查看用量凭据");
  await page.getByRole("button", {name: "发送", exact: true}).click();
  await expect(page.getByRole("log", {name: "当前会话"})).toContainText("SYNTHETIC 原消息回执回复");
  await page.getByRole("button", {name: "回复用模", exact: true}).click();
  const notice = page.getByRole("status").filter({hasText: "最近一条回复使用"});
  await expect(notice).toContainText("最近一条回复使用 fixture-answered");
  await expect(notice).toContainText("本条实际用量和费用未知");
  await expect(notice).not.toContainText(/fixture-text|fixture-checked|7623|16384|2048|3 \/ 8/);
  expect(posts).toBe(1);
  expect(state.requests.filter(({method, path}) => method !== "GET" || path.startsWith("receipts/"))).toHaveLength(0);
  await noHorizontalOverflow(page);
});

test("Model status distinguishes saved default, Core fallback, and local readiness",async({page})=>{
  const state=await installMock(page);
  state.providerStatus={readiness:{state:"READY_LOCAL_GATES",
    route:{operation:"COGNITION",model_profile_id:"runtime-old",remote_model_id:"fixture-running",selection:"FALLBACK"},
    budget:{calls_last_day:3,limits:{calls_per_day:8}}}};
  await open(page,"models");
  const status=page.getByRole("region",{name:"对话模型运行状态"});
  await expect(status).toContainText("已保存的默认模型：fixture-text");
  await expect(status).toContainText("Core 检查的模型：fixture-running（备用）");
  await expect(status).toContainText("等待真实回复确认");
  await expect(status).toContainText("3 / 8 次");
  expect(state.requests.filter(request=>request.method!=="GET")).toHaveLength(0);
});

test('SYNTHETIC simple model setup checks catalog only when requested and reports its limits',async({page})=>{
  const state=await installMock(page);
  state.capabilities={provider_configuration_write:true,provider_model_discovery:true};
  const saved=structuredClone(providerSettings);let revision=saved.revision;
  const commands:Record<string,unknown>[]=[];let reads=0;
  let outcome:'found'|'partial'|'missing'|'auth'|'mismatch'|'badformat'|'delayed'='found';
  let release!:()=>void;const barrier=new Promise<void>(resolve=>{release=resolve;});
  await page.route(`**${API}views/settings`,route=>route.fulfill({status:200,json:envelope(state,
    {...viewData(state,'settings'),provider_settings:{...saved,revision}})}));
  await page.route(`**${API}providers/commands`,async route=>{
    const body=route.request().postDataJSON();commands.push(body.command);
    if(body.command.provider)saved.providers.push({...body.command.provider,revision:1,secret_state:'AVAILABLE'});
    if(body.command.model)saved.models.push(body.command.model);
    revision++;state.revision++;
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{configuration_revision:revision}})});
  });
  await page.route(`**${API}providers/models?*`,async route=>{
    reads++;const query=new URL(route.request().url()).searchParams;
    const configured=commands[0].provider as Record<string,unknown>;
    expect(query.get('provider_profile_id')).toBe(configured.provider_profile_id);
    expect(query.get('profile_revision')).toBe('1');
    if(outcome==='auth')return route.fulfill({status:502,json:{code:'PROVIDER_CATALOG_AUTH'}});
    if(outcome==='delayed')await barrier;
    return route.fulfill({status:200,json:envelope(state,{
      provider_profile_id:outcome==='mismatch'?'provider.other':configured.provider_profile_id,
      profile_revision:1,models:outcome==='badformat'?42:outcome==='found'?['deepseek-chat']:['other-model'],
      truncated:outcome==='partial',...(outcome==='found'?{retry_after_ms:1000}:{}),
      qualification:'NOT_ESTABLISHED',inference_calls:0})});
  });
  await open(page,'models');const setup=page.locator('.next-setup');
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  await expect(setup).toContainText('供应商与模型已保存');
  expect(commands).toHaveLength(2);expect(reads).toBe(0);
  const check=setup.getByRole('button',{name:'检查模型目录连接',exact:true});
  await check.click();await expect(setup).toContainText('已读取服务商目录并找到所选模型；能否实际对话仍需使用时验证。');
  await expect(setup.getByRole('button',{name:/秒后可再次检查/})).toBeDisabled();
  await expect(check).toBeEnabled({timeout:3000});expect(reads).toBe(1);
  outcome='partial';await check.click();await expect(setup).toContainText('已读取部分目录，尚未找到所选模型');
  outcome='missing';await check.click();await expect(setup).toContainText('已读取服务商目录，但未列出所选模型');
  outcome='auth';await check.click();await expect(setup).toContainText('服务商未接受凭据，请检查 API Key 和账户权限。');
  outcome='mismatch';await check.click();await expect(setup).toContainText('模型配置已更新，请刷新后重新确认。');
  outcome='badformat';await check.click();await expect(setup).toContainText('服务商返回的列表格式不兼容，请直接填写模型名称。');
  const model=saved.models.find(m=>m.model_profile_id===(commands[1].model as Record<string,unknown>).model_profile_id)!;
  model.remote_model_id='changed-model';revision++;
  await check.click();await expect(setup).toContainText('已保存的服务商或模型已被修改');
  expect(reads).toBe(6);model.remote_model_id='deepseek-chat';revision++;
  expect(commands).toHaveLength(2);
  expect(state.requests.some(r=>r.path==='messages'||r.path==='providers/credential')).toBe(false);
  await noHorizontalOverflow(page);
  outcome='delayed';await check.click();await expect.poll(()=>reads).toBe(7);
  await page.getByRole('button',{name:'退出并清除本机视图'}).click();release();
  await expect(page.locator('.next-setup')).toHaveCount(0);
  await expect(page.getByText('已读取服务商目录并找到所选模型；能否实际对话仍需使用时验证。',{exact:true})).toHaveCount(0);
  expect(reads).toBe(7);expect(commands).toHaveLength(2);
});

test('SYNTHETIC simple and advanced model catalog share server cooldown',async({page})=>{
  const state=await installMock(page);
  state.capabilities={provider_configuration_write:true,provider_model_discovery:true};
  const saved=structuredClone(providerSettings);let revision=saved.revision,reads=0,hold=false;
  let release!:()=>void;const barrier=new Promise<void>(resolve=>{release=resolve;});
  await page.route(`**${API}views/settings`,route=>route.fulfill({status:200,json:envelope(state,
    {...viewData(state,'settings'),provider_settings:{...saved,revision}})}));
  await page.route(`**${API}providers/commands`,route=>{
    const body=route.request().postDataJSON();
    if(body.command.provider)saved.providers.push({...body.command.provider,revision:1,secret_state:'AVAILABLE'});
    if(body.command.model)saved.models.push(body.command.model);
    revision++;state.revision++;
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{configuration_revision:revision}})});
  });
  await page.route(`**${API}providers/models?*`,async route=>{
    reads++;if(hold){await barrier;return route.fulfill({status:502,json:{code:'PROVIDER_CATALOG_AUTH',retry_after_ms:3000}});}
    const query=new URL(route.request().url()).searchParams;
    return route.fulfill({status:200,json:envelope(state,{provider_profile_id:query.get('provider_profile_id'),
      profile_revision:1,models:['deepseek-chat'],truncated:false,retry_after_ms:10000})});
  });
  await open(page,'models');
  await page.clock.install({time:new Date('2030-01-01T00:00:00Z')});
  await page.clock.pauseAt(new Date('2030-01-01T00:00:01Z'));
  const setup=page.locator('.next-setup');
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  const check=setup.getByRole('button',{name:'检查模型目录连接',exact:true});
  await expect(check).toBeVisible();
  await check.click();
  const advanced=page.getByLabel('读取服务商模型').getByRole('button',{name:/读取 .* 模型/});
  await expect(advanced).toBeDisabled();
  await expect(setup.getByRole('button',{name:/秒后可再次检查/})).toBeDisabled();
  expect(reads).toBe(1);
  await page.clock.runFor(9000);await expect(advanced).toBeDisabled();
  await page.clock.runFor(1000);await expect(advanced).toBeEnabled();
  await advanced.click();
  await expect(setup.getByRole('button',{name:/秒后可再次检查/})).toBeDisabled();
  expect(reads).toBe(2);
  await page.clock.runFor(9000);await expect(setup.getByRole('button',{name:/秒后可再次检查/})).toBeDisabled();
  await page.clock.runFor(1000);await expect(check).toBeEnabled();
  expect(reads).toBe(2); // No automatic retry at expiry.
  hold=true;await advanced.click();await expect.poll(()=>reads).toBe(3);
  await expect(check).toBeDisabled(); // Advanced request is still in flight.
  await go(page,'memories');await go(page,'models','settings');
  await expect(advanced).toBeDisabled();await expect(check).toBeDisabled();
  expect(reads).toBe(3);
  release();
  await expect(page.getByText('服务商未接受凭据，请检查 API Key 和账户权限。')).toBeVisible();
  await expect(advanced).toBeDisabled();
  await expect(setup.getByRole('button',{name:/秒后可再次检查/})).toBeDisabled();
  await page.clock.runFor(2000);await expect(advanced).toBeDisabled();
  await page.clock.runFor(1000);await expect(advanced).toBeEnabled();await expect(check).toBeEnabled();
  expect(reads).toBe(3);
});

for(const outcome of ['MODEL_REJECTED','PROVIDER_UNKNOWN','MODEL_UNKNOWN'] as const) test(`SYNTHETIC model setup resumes original steps: ${outcome}`, async({page})=>{
  const state=await installMock(page);state.capabilities={provider_configuration_write:true};
  const saved=structuredClone(providerSettings);
  const commands:Record<string,unknown>[]=[];
  let pendingId='',reads=0,settled=false,loseRead=false;
  await page.route(`**${API}views/settings`,route=>{
    if(loseRead){loseRead=false;return route.abort('failed');}
    return route.fulfill({status:200,json:envelope(state,{...viewData(state,'settings'),provider_settings:saved})});
  });
  await page.route(`**${API}providers/commands`,async route=>{
    const body=route.request().postDataJSON(),command=body.command;commands.push(command);
    expect(command.expected_revision).toBe(saved.revision);
    if(outcome==='MODEL_REJECTED' && command.operation==='UPSERT_MODEL' && commands.length===2)
      return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'REJECTED',
        dispatch_happened:false,error:'PROVIDER_CONFIG_REVISION_CONFLICT'})});
    if(command.provider)saved.providers.push({...command.provider,revision:1,secret_state:'MISSING'});
    if(command.model)saved.models.push(command.model);
    saved.revision++;state.revision++;
    const lost=outcome==='PROVIDER_UNKNOWN' && command.operation==='UPSERT_PROVIDER'
      || outcome==='MODEL_UNKNOWN' && command.operation==='UPSERT_MODEL';
    if(lost){pendingId=body.client_request_id;loseRead=outcome==='PROVIDER_UNKNOWN';return route.abort('failed');}
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:'VERIFIED',
      dispatch_happened:true,result:{configuration_revision:saved.revision}})});
  });
  await page.route(`**${API}receipts/*`,route=>{
    expect(route.request().url().split('/').at(-1)).toBe(pendingId);reads++;
    return route.fulfill({status:200,json:envelope(state,{receipt_id:pendingId,state:settled?'VERIFIED':'UNKNOWN',
      dispatch_happened:settled?true:'UNKNOWN',...(settled?{result:{configuration_revision:saved.revision}}:{})})});
  });
  await open(page,'models');const setup=page.locator('.next-setup');
  await setup.getByRole('button',{name:'保存模型配置',exact:true}).click();
  if(outcome==='MODEL_REJECTED'){
    await expect(setup.getByRole('button',{name:'继续配置',exact:true})).toBeVisible({timeout:1500});
    await setup.getByRole('button',{name:'继续配置',exact:true}).click();
    expect(reads).toBe(0);
  }else{
    if(outcome==='PROVIDER_UNKNOWN'){
      await expect(setup).toContainText('已核验步骤保留');
      await page.getByRole('button',{name:'刷新真实状态',exact:true}).click();
      await go(page,'home');await go(page,'models','settings');
    }
    const resume=setup.getByRole('button',{name:'核验并继续配置',exact:true});
    await expect(resume).toBeVisible({timeout:1500});
    const count=commands.length;await resume.click();
    await expect.poll(()=>reads).toBe(1);expect(commands).toHaveLength(count);
    await expect(resume).toBeEnabled();settled=true;await resume.click();
    await expect.poll(()=>reads).toBe(2);
  }
  await expect(setup).toContainText('供应商与模型已保存');
  expect(commands.filter(c=>c.operation==='UPSERT_PROVIDER')).toHaveLength(1);
  const modelCommands=commands.filter(c=>c.operation==='UPSERT_MODEL');
  expect(modelCommands).toHaveLength(outcome==='MODEL_REJECTED'?2:1);
  const provider=commands[0].provider as Record<string,unknown>;
  expect(modelCommands.every(c=>(c.model as Record<string,unknown>).provider_profile_id===provider.provider_profile_id)).toBe(true);
  if(modelCommands.length===2)expect((modelCommands[0].model as Record<string,unknown>).model_profile_id)
    .toBe((modelCommands[1].model as Record<string,unknown>).model_profile_id);
  expect(commands.some(c=>c.operation==='SET_CAPABILITY_ROUTE')).toBe(false);
  expect(state.requests.some(r=>['messages','host/operations','providers/credential','providers/models'].includes(r.path))).toBe(false);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain(String(provider.provider_profile_id));
  await noHorizontalOverflow(page);
});

for(const variant of ['VERIFIED','UNKNOWN','REJECTED','PROFILE_CHANGED','ANTHROPIC','RESTARTED'] as const) test(`SYNTHETIC runtime budget: explicit consent and ${variant} receipt`,async({page})=>{
  const outcome=variant==='ANTHROPIC'?'VERIFIED':variant==='RESTARTED'?'UNKNOWN':variant;
  const state=await installMock(page);
  state.capabilities={provider_configuration_write:true,provider_runtime_configuration:true};
  let configRevision=3,day=6,posts=0,receiptReads=0,requestId='',profileRevision=1,background=false,settled=false;
  const verifiedBudget=()=>({configuration_revision:configRevision,provider_profile_id:'provider-a',profile_revision:1,
    runtime_applied:false,restart_required:true,network_calls:0});
  const runtime=()=>({configuration_revision:configRevision,can_configure:true,background_cognition_enabled:background,provider_hosts:[],remote_privacy:['PUBLIC','PROJECT'],
    limits:{calls_per_day:day,calls_per_hour:4,per_provider_calls_per_day:6,per_call_reserved_cost_micro:500,total_calls:20,total_reserved_cost_micro:10000},
    output_tokens:1024,context_tokens:8192,profiles:[{provider_profile_id:'provider-a',profile_revision:profileRevision,
      display_name:'SYNTHETIC Text Resource',host:profileRevision===1?'provider-a.example':'changed.example',enabled:true,locality:'REMOTE',
      protocol:variant==='ANTHROPIC'?'ANTHROPIC':'OPENAI_COMPATIBLE_CHAT',per_call_reserved_cost_micro:1000}],network_calls:0});
  await page.route(`**${API}providers/runtime`,async route=>{
    if(route.request().method()==='GET')return route.fulfill({status:200,json:envelope(state,runtime())});
    const body=route.request().postDataJSON();posts++;requestId=body.client_request_id;
    expect(body).toMatchObject({provider_profile_id:'provider-a',profile_revision:1,configuration_revision:3,
      consent:true,background_cognition_enabled:true,calls_per_day:7,calls_per_hour:4,per_provider_calls_per_day:6,per_call_reserved_cost_micro:500});
    expect(JSON.stringify(body)).not.toMatch(/api_key|credential|secret|password/);
    if(outcome!=='REJECTED'){configRevision++;day=7;background=true;state.revision++;}
    if(outcome==='UNKNOWN')return route.abort('failed');
    return route.fulfill({status:200,json:envelope(state,{receipt_id:requestId,state:outcome,operation:'PROVIDER_RUNTIME_CONFIGURATION',
      dispatch_happened:outcome==='VERIFIED',...(outcome==='REJECTED'?{error:'LIFE_CONFIG_REVISION_CONFLICT'}:
      {result:verifiedBudget()})})});
  });
  await page.route(`**${API}receipts/*`,route=>{
    receiptReads++;return route.fulfill({status:200,json:envelope(state,{receipt_id:requestId,operation:'PROVIDER_RUNTIME_CONFIGURATION',
      state:settled?'VERIFIED':'UNKNOWN',dispatch_happened:true,...(settled?{result:verifiedBudget()}:{})})});
  });
  await open(page,'models');
  const panel=page.getByLabel('模型运行预算',{exact:true});
  await expect(panel).toBeVisible();
  const save=panel.getByRole('button',{name:'保存运行预算',exact:true});
  await expect(save).toBeDisabled();expect(posts).toBe(0);
  await panel.getByLabel('每日请求上限',{exact:true}).fill('7');
  const consent=panel.getByRole('checkbox',{name:/我允许向/});
  await consent.check();
  const backgroundChoice=panel.getByRole('checkbox',{name:'后台按需使用模型',exact:true});
  await expect(backgroundChoice).not.toBeChecked();await backgroundChoice.check();
  await expect(consent).not.toBeChecked();await expect(save).toBeDisabled();
  await consent.check();
  if(outcome==='PROFILE_CHANGED'){
    profileRevision=2;
    await page.getByRole('button',{name:'刷新真实状态',exact:true}).click();
    await expect(panel.getByRole('checkbox',{name:/我允许向 changed.example/})).not.toBeChecked();
    await expect(save).toBeDisabled();expect(posts).toBe(0);
    await noHorizontalOverflow(page);return;
  }
  await save.click();
  const reviewRestart=panel.getByRole('button',{name:'前往宿主管理',exact:true});
  if(outcome==='VERIFIED'){
    await expect(page.getByText('最近操作 · 已完成',{exact:true})).toBeVisible();
    await expect(panel.getByRole('checkbox',{name:'后台按需使用模型',exact:true})).toBeChecked();
    await expect(page.getByText('运行预算、连接与后台模型设置已保存。请明确重启以应用；重启前仍使用原设置，尚未因保存调用模型。',{exact:true})).toBeVisible();
    await expect(panel.getByRole('checkbox',{name:/我允许向/})).not.toBeChecked();
    await expect(reviewRestart).toBeEnabled();
    await expect(panel).toContainText('已保存预算版本 4，等待宿主重启。');
    configRevision++;
    await page.getByRole('button',{name:'刷新真实状态',exact:true}).click();
    await expect(reviewRestart).toHaveCount(0);
  }else if(variant==='RESTARTED'){
    await expect(page.getByText('最近操作 · 待确认',{exact:true})).toBeVisible();
    state.run = state.run === 'd'.repeat(32) ? 'e'.repeat(32) : 'd'.repeat(32);
    settled=true;
    await page.reload();
    const recovery=page.getByRole('region',{name:'待核验宿主操作',exact:true});
    await expect(recovery).toContainText(requestId);
    await recovery.getByRole('button',{name:'核验宿主回执',exact:true}).click();
    await expect(page.getByText('最近操作 · 已完成',{exact:true})).toBeVisible();
    await expect(recovery).toHaveCount(0);
    await expect(reviewRestart).toHaveCount(0);
    expect(receiptReads).toBe(1);
  }else if(outcome==='UNKNOWN'){
    await expect(page.getByText('最近操作 · 待确认',{exact:true})).toBeVisible();
    await page.getByText('最近操作 · 待确认',{exact:true}).click();
    await page.getByRole('button',{name:'核验当前回执',exact:true}).click();
    await expect.poll(()=>receiptReads).toBe(1);
    await expect(page.getByText('最近操作 · 待确认',{exact:true})).toBeVisible();
    await expect(page.getByText(/运行预算、连接与后台模型设置已保存/)).toHaveCount(0);
    await expect(reviewRestart).toHaveCount(0);
    settled=true;
    await page.getByRole('button',{name:'核验当前回执',exact:true}).click();
    await expect.poll(()=>receiptReads).toBe(2);
    await expect(reviewRestart).toBeEnabled();
  }else{
    await expect(page.getByText('最近操作 · 未执行',{exact:true})).toBeVisible();expect(configRevision).toBe(3);
  }
  if(outcome!=='UNKNOWN')await expect(reviewRestart).toHaveCount(0);
  expect(posts).toBe(1);
  expect(state.requests.some(r=>['messages','host/operations','host/confirmations','providers/models','providers/credential'].includes(r.path))).toBe(false);
  await noHorizontalOverflow(page);
});

for(const outcome of ['VERIFIED','UNKNOWN'] as const)test(`SYNTHETIC deferred individual review: ${outcome} child keeps speech and review distinct`,async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:false,chat_streaming:false};
  await open(page,'chat');
  const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC original input');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect.poll(()=>state.messageRoutes?.length).toBe(1);
  await input.fill('SYNTHETIC continued input');await page.getByRole('button',{name:'发送',exact:true}).click();
  const first=state.messageRoutes![0].request().postDataJSON();
  await state.messageRoutes![0].fulfill({status:200,json:envelope(state,{receipt_id:first.client_request_id,
    operation:'MESSAGE',state:'VERIFIED',dispatch_happened:true,result:{state:'SHADOW_INPUT_REVIEWED_NO_REPLY',
      render_state:'DEFERRED_TO_CONTINUATION',message_memory_id:'memory.original',respond_to_memory_ids:[],
      text:null,raw_body_persisted:false,exchange_record_id:null,external_delivery:false,
      completion_kind:'SUBJECT_REVIEW_NOT_SOCIAL_DELIVERY'}})});
  await expect(page.getByText('已接续，未单独回复',{exact:true})).toBeVisible();
  await expect.poll(()=>state.messageRoutes?.length).toBe(2);
  const child=state.messageRoutes![1].request().postDataJSON();
  expect(child.client_request_id).not.toBe(first.client_request_id);
  await state.messageRoutes![1].fulfill({status:200,json:envelope(state,{receipt_id:child.client_request_id,
    operation:'MESSAGE',state:outcome,dispatch_happened:true,result:outcome==='VERIFIED'?{
      state:'SHADOW_REPLY_CANDIDATE',render_state:'UNVERIFIED_MODEL_WORDING',text:'SYNTHETIC one combined response',
      message_memory_id:'memory.child',respond_to_memory_ids:['memory.original','memory.child'],
      reply_response_id:'cycle.child',external_delivery:false}: {}})});
  if(outcome==='VERIFIED'){
    await expect(page.getByText('SYNTHETIC one combined response',{exact:true})).toHaveCount(1);
    await expect(page.getByText('回应见下方',{exact:true})).toHaveCount(1);
    await expect(page.getByText('已接续，未单独回复',{exact:true})).toHaveCount(0);
  }else{
    await expect(page.getByText('已接续，未单独回复',{exact:true})).toBeVisible();
    await expect(page.getByText('SYNTHETIC one combined response',{exact:true})).toHaveCount(0);
  }
  expect(state.messageBodies).toHaveLength(2);await noHorizontalOverflow(page);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain('SYNTHETIC original input');
});

// Real SDK ReadableStream decoding, controlled synthetic chunks. The mocked
// transport remains explicitly distinct from the actual TLS/Core qualification.
async function controlledRootStream(page:Page,state:MockState,admitImmediately=true){
  await page.evaluate(({template,admitImmediately})=>{
    type StreamFixture={body:Record<string,unknown>;admit:()=>void;finish:(receipt:Record<string,unknown>|null)=>void};
    const target=window as Window & {nanaStreamFixture?:StreamFixture};
    const original=window.fetch.bind(window);
    window.fetch=(url,init)=>{
      if(!String(url).endsWith('/messages/stream'))return original(url,init);
      const body=JSON.parse(String(init?.body));const encoder=new TextEncoder();
      const stream=new ReadableStream<Uint8Array>({start(controller){
        const frame=(value:unknown)=>controller.enqueue(encoder.encode(JSON.stringify(value)+'\n'));
        const admit=()=>frame({event:'progress',message_id:body.client_request_id,sequence:1,
          data:{...template,data:{state:'PROVISIONAL_MODEL_DRAFT',text:'SYNTHETIC unsent root draft'}}});
        target.nanaStreamFixture={body,admit,finish(receipt){
          if(receipt===null){controller.error(new Error('SYNTHETIC lost root stream'));return;}
          frame({event:'receipt',message_id:body.client_request_id,data:{...template,data:receipt}});controller.close();
        }};
        if(admitImmediately)admit();
      }});
      return Promise.resolve(new Response(stream,{status:200,headers:{'Content-Type':'application/x-ndjson'}}));
    };
  },{template:envelope(state,{}),admitImmediately});
}
async function rootFixtureBody(page:Page){
  return page.evaluate(()=>((window as Window & {nanaStreamFixture?:{body:Record<string,unknown>}}).nanaStreamFixture?.body));
}
async function finishRootStream(page:Page,receipt:Record<string,unknown>|null){
  await page.evaluate(value=>(window as Window & {nanaStreamFixture?:{finish:(value:Record<string,unknown>|null)=>void}})
    .nanaStreamFixture!.finish(value),receipt);
}
for(const outcome of ['VERIFIED','UNKNOWN','ROOT_LOST'] as const)test(`SYNTHETIC concurrent continuation ${outcome} preserves independent receipts`,async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:false,conversation_continuation:true,chat_streaming:true};
  await open(page,'chat');await controlledRootStream(page,state);
  const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC active thought');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByText('SYNTHETIC unsent root draft',{exact:true})).toBeVisible();
  const root=(await rootFixtureBody(page))!;
  await input.fill('SYNTHETIC continuation during thought');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect.poll(()=>state.messageRoutes?.length).toBe(1);
  const child=state.messageRoutes![0].request().postDataJSON();
  expect(child.continuation_of).toBe(root.client_request_id);expect(child.client_request_id).not.toBe(root.client_request_id);
  await expect(page.getByText('SYNTHETIC unsent root draft',{exact:true})).toHaveCount(0);
  await input.fill('SYNTHETIC third still waiting');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByText('等前一条回复后再发送；现在还没有送出。',{exact:true})).toBeVisible();
  expect(state.messageRoutes).toHaveLength(1);
  if(outcome!=='UNKNOWN')await page.getByRole('button',{name:'取消这条待发消息'}).click();
  await state.messageRoutes![0].fulfill({status:200,json:envelope(state,{receipt_id:child.client_request_id,
    client_request_id:child.client_request_id,operation:'MESSAGE',no_retry:true,state:outcome==='UNKNOWN'?'UNKNOWN':'VERIFIED',
    dispatch_happened:true,result:outcome==='UNKNOWN'?{}:{state:'SHADOW_REPLY_CANDIDATE',
      render_state:'UNVERIFIED_MODEL_WORDING',text:'SYNTHETIC actual combined wording',
      message_memory_id:'memory.continued',respond_to_memory_ids:['memory.active','memory.continued'],reply_response_id:'cycle.continued'}})});
  if(outcome!=='UNKNOWN')await expect(page.getByText('SYNTHETIC actual combined wording',{exact:true})).toHaveCount(1);
  await finishRootStream(page,outcome==='ROOT_LOST'?null:{receipt_id:root.client_request_id,
    client_request_id:root.client_request_id,operation:'MESSAGE',no_retry:true,state:'VERIFIED',dispatch_happened:true,
    result:{state:'SHADOW_INPUT_REVIEWED_NO_REPLY',render_state:'DEFERRED_TO_CONTINUATION',text:null,
      raw_body_persisted:false,exchange_record_id:null,message_memory_id:'memory.active',respond_to_memory_ids:[],reply_response_id:null,
      external_delivery:false,completion_kind:'SUBJECT_REVIEW_NOT_SOCIAL_DELIVERY'}});
  if(outcome==='VERIFIED')await expect(page.getByText('回应见下方',{exact:true})).toHaveCount(1);
  else if(outcome==='UNKNOWN'){
    await expect(page.getByText('已接续，未单独回复',{exact:true})).toBeVisible();
    await expect(page.getByText('SYNTHETIC actual combined wording',{exact:true})).toHaveCount(0);
    await expect(page.getByText('SYNTHETIC third still waiting',{exact:true})).toHaveCount(0);
  }else await expect(page.getByText('SYNTHETIC actual combined wording',{exact:true})).toHaveCount(1);
  expect(state.messageRoutes).toHaveLength(1);await noHorizontalOverflow(page);
  expect(await page.evaluate(()=>JSON.stringify(Object.entries(localStorage)))).not.toContain('SYNTHETIC active thought');
});

test('SYNTHETIC concurrent continuation closed window falls back only before reservation with original ID',async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:false,conversation_continuation:true,chat_streaming:true};
  await open(page,'chat');await controlledRootStream(page,state);const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC finishing root');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByText('SYNTHETIC unsent root draft',{exact:true})).toBeVisible();
  const root=(await rootFixtureBody(page))!;
  await input.fill('SYNTHETIC too late to regroup');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect.poll(()=>state.messageRoutes?.length).toBe(1);const child=state.messageRoutes![0].request().postDataJSON();
  await state.messageRoutes![0].fulfill({status:409,json:{code:'CONTINUATION_WINDOW_CLOSED'}});
  await expect(page.getByText('等前一条回复后再发送；现在还没有送出。',{exact:true})).toBeVisible();
  expect(state.messageRoutes).toHaveLength(1);
  await finishRootStream(page,{receipt_id:root.client_request_id,client_request_id:root.client_request_id,
    operation:'MESSAGE',no_retry:true,state:'VERIFIED',dispatch_happened:true,result:{text:'SYNTHETIC root already replied'}});
  // The ordinary fallback is a new root stream with the exact original child ID.
  await expect.poll(async()=>String((await rootFixtureBody(page))?.client_request_id)).toBe(child.client_request_id);
  const fallback=(await rootFixtureBody(page))!;expect(fallback.continuation_of).toBeUndefined();
  await finishRootStream(page,{receipt_id:fallback.client_request_id,client_request_id:fallback.client_request_id,
    operation:'MESSAGE',no_retry:true,state:'VERIFIED',dispatch_happened:true,result:{text:'SYNTHETIC ordinary followup'}});
  await expect(page.getByText('SYNTHETIC ordinary followup',{exact:true})).toBeVisible();
  await expect(page.getByText('SYNTHETIC root already replied',{exact:true})).toBeVisible();
});

for(const boundary of ['RETENTION','PRIVACY'] as const)test(`SYNTHETIC concurrent continuation keeps ${boundary} as ordinary queued input`,async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:false,conversation_continuation:true,chat_streaming:true,shared_life_retention:true};
  state.privacyScope=['PUBLIC','PROJECT','PERSONAL'];state.roles=['READER','CONVERSATION','PRIVATE_CONTEXT'];
  await open(page,'chat');await controlledRootStream(page,state);const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC original public scope');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByText('SYNTHETIC unsent root draft',{exact:true})).toBeVisible();
  const root=(await rootFixtureBody(page))!;
  await page.locator('.next-send-options > summary').click();
  await page.getByLabel(boundary==='RETENTION'?'记住这次共同经历':'本次包含个人内容',{exact:false}).check();
  await input.fill('SYNTHETIC separately scoped input');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByText('等前一条回复后再发送；现在还没有送出。',{exact:true})).toBeVisible();
  expect(state.messageRoutes||[]).toHaveLength(0);
  await finishRootStream(page,{receipt_id:root.client_request_id,client_request_id:root.client_request_id,
    operation:'MESSAGE',no_retry:true,state:'VERIFIED',dispatch_happened:true,result:{text:'SYNTHETIC first scoped reply'}});
  await expect.poll(async()=>String((await rootFixtureBody(page))?.client_request_id)).not.toBe(root.client_request_id);
  const next=(await rootFixtureBody(page))!;expect(next.continuation_of).toBeUndefined();
  if(boundary==='RETENTION')expect(next.retain_shared_life).toBe(true);
  else expect(next.privacy_class).toBe('PERSONAL');
  await finishRootStream(page,{receipt_id:next.client_request_id,client_request_id:next.client_request_id,
    operation:'MESSAGE',no_retry:true,state:'VERIFIED',dispatch_happened:true,result:{text:'SYNTHETIC separately scoped reply'}});
  await expect(page.getByText('SYNTHETIC separately scoped reply',{exact:true})).toBeVisible();
});

test('SYNTHETIC concurrent continuation waits for admission and respects disabled draft streaming',async({page})=>{
  const state=await installMock(page);state.delayMessage=true;
  state.capabilities={conversation_sequence:false,conversation_continuation:true,chat_streaming:true};
  await page.addInitScript(()=>localStorage.setItem('nana-space.preferences.v1',JSON.stringify({streamReplies:false})));
  await open(page,'chat');await controlledRootStream(page,state,false);const input=page.getByLabel('输入消息');
  await input.fill('SYNTHETIC not yet admitted');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect.poll(async()=>Boolean(await rootFixtureBody(page))).toBe(true);const root=(await rootFixtureBody(page))!;
  await input.fill('SYNTHETIC early second input');await page.getByRole('button',{name:'发送',exact:true}).click();
  await expect(page.getByText('等前一条回复后再发送；现在还没有送出。',{exact:true})).toBeVisible();
  expect(state.messageRoutes||[]).toHaveLength(0);
  await page.evaluate(()=>(window as Window & {nanaStreamFixture?:{admit:()=>void}}).nanaStreamFixture!.admit());
  await expect.poll(()=>state.messageRoutes?.length).toBe(1);
  const child=state.messageRoutes![0].request().postDataJSON();expect(child.continuation_of).toBe(root.client_request_id);
  await expect(page.getByText('SYNTHETIC unsent root draft',{exact:true})).toHaveCount(0);
  await state.messageRoutes![0].fulfill({status:200,json:envelope(state,{receipt_id:child.client_request_id,
    state:'VERIFIED',dispatch_happened:true,result:{text:'SYNTHETIC early input received'}})});
  await finishRootStream(page,{receipt_id:root.client_request_id,client_request_id:root.client_request_id,
    operation:'MESSAGE',no_retry:true,state:'VERIFIED',dispatch_happened:true,result:{text:'SYNTHETIC first result'}});
  await expect(page.getByText('SYNTHETIC early input received',{exact:true})).toBeVisible();
});

for (const outcome of ['VERIFIED','UNKNOWN'] as const) test(`NanaLink phone setup: ${outcome} keeps account authorization separate`,async({page},info)=>{
  const state=await installMock(page);
  state.capabilities={platform_configuration_write:true};state.roles=['READER','HOST_ADMIN'];
  let rows:Record<string,unknown>[]=[];
  const writes:Record<string,unknown>[]=[];
  await page.route(`**${API}platform/status`,route=>route.fulfill({status:200,json:envelope(state,{
    configuration_revision:4+rows.length,channels:rows,nanalink:{schema_version:1,sessions:[]}})}));
  await page.route(`**${API}platform/setup`,async route=>{
    const body=route.request().postDataJSON() as Record<string,unknown>;writes.push(body);
    rows=[{platform:'qq',channel_id:'link.fixture',account_label:'账号尾号 0042',conversation_kind:'private',enabled:false,read_authorized:false,send_configured:false,
      secret_state:'MISSING',state:'PENDING_OWNER_RESTART'}];state.revision++;
    await route.fulfill({status:200,json:envelope(state,{state:outcome,receipt_id:body.idempotency_key,
      result:outcome==='VERIFIED'?{enabled:false,read_authorized:false,send_authorized:false}: {}})});
  });
  await open(page,'devices');await page.getByRole('button',{name:'添加平台连接'}).click();
  await expect(page.getByLabel('连接平台')).toBeVisible();
  await page.getByLabel('QQ连接方式').selectOption('official');
  await expect(page.getByText('官方Bot复用已授权宿主会话',{exact:false})).toBeVisible();
  await expect(page.getByRole('button',{name:'保存连接配置'})).toBeVisible();
  await page.getByLabel('QQ连接方式').selectOption('onebot');
  await page.getByLabel('平台账号',{exact:true}).fill('42');await page.getByLabel('会话对象',{exact:true}).fill('43');
  await expect(page.getByLabel('OneBot服务地址')).not.toBeVisible();
  await page.getByRole('button',{name:'保存连接配置'}).click();
  await expect(page.getByText(outcome==='VERIFIED'?'连接配置已保存并保持暂停。下一步由已授权宿主绑定账号会话与读取范围，再启动入口。':'保存结果待核对，请刷新查看，勿重复提交。',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'启用已授权入口'})).toBeDisabled();
  expect(writes).toHaveLength(1);expect(writes[0].method).toBe('qq.onebot');expect(writes[0]).not.toHaveProperty('send_authorized');
  await noHorizontalOverflow(page);
  if(info.project.name==='phone-390')await page.screenshot({path:`test-results/nanalink-${outcome}.png`,fullPage:true});
});

test('NanaLink health: connected session does not invent received events or delivery',async({page})=>{
  const state=await installMock(page);state.capabilities={platform_configuration_write:true};
  await page.route(`**${API}platform/status`,route=>route.fulfill({status:200,json:envelope(state,{
    configuration_revision:4,channels:[{platform:'qq',channel_id:'primary',account_label:'账号尾号 0042',conversation_kind:'private',enabled:true,read_authorized:true,send_configured:false,
      secret_state:'AVAILABLE',state:'NOT_OBSERVED'},
      {platform:'bilibili',channel_id:'bili',account_label:'B站账号',conversation_kind:'comment',enabled:true,read_authorized:true,send_configured:false,
       secret_state:'AVAILABLE',state:'NOT_OBSERVED'}],nanalink:{schema_version:1,sessions:[{platform:'qq',channel_id:'primary',
      health:{connection:'CONNECTED',login:'AUTHENTICATED',receive:'NOT_OBSERVED',reconnects:1},
      capabilities:[{name:'message.receive',available:true},{name:'message.edit',available:false}]},
      {platform:'bilibili',channel_id:'bili',health:{connection:'CONNECTED',login:'AUTHENTICATED',receive:'HEALTHY',reconnects:0},
      capabilities:[
        {name:'notification.reply',available:false,reason:'PRIVATE_READ_OR_CHANNEL_DISABLED'},
        {name:'video.frames',available:true,reason:'ORIGINAL_C_GRANT_AND_SOURCE_REQUIRED'}]}]}})}));
  await open(page,'devices');await expect(page.getByRole('heading',{name:'QQ · 账号尾号 0042 · 私聊'})).toBeVisible();
  await expect(page.getByText('会话已连接 · 还未收到事件',{exact:true})).toBeVisible();
  const qq=page.locator('article').filter({has:page.getByRole('heading',{name:'QQ · 账号尾号 0042 · 私聊'})});
  const bili=page.locator('article').filter({has:page.getByRole('heading',{name:'哔哩哔哩 · B站账号 · 评论'})});
  await expect(qq.getByText('尚无本次运行的投递记录',{exact:true})).toBeVisible();
  await qq.getByText('此连接支持的能力',{exact:true}).click();
  await expect(page.getByText('编辑消息 · 未就绪或暂不支持',{exact:true})).toBeVisible();
  await bili.getByText('此连接支持的能力',{exact:true}).click();
  await expect(page.getByText('接收回复通知 · 需启用通道并授权读取私人通知',{exact:true})).toBeVisible();
  await expect(page.getByText('读取视频故事板帧 · 可由主体选择，仍需来源和授权',{exact:true})).toBeVisible();
  await noHorizontalOverflow(page);

});

test('NanaLink phone health explains a mismatched account',async({page})=>{
  const state=await installMock(page);state.capabilities={platform_configuration_write:true};
  await page.route(`**${API}platform/status`,route=>route.fulfill({status:200,json:envelope(state,{
    configuration_revision:4,channels:[{platform:'qq',channel_id:'primary',account_label:'账号尾号 0042',
      conversation_kind:'private',enabled:true,read_authorized:true,send_configured:false,secret_state:'AVAILABLE',state:'NOT_OBSERVED'},
      {platform:'bilibili',channel_id:'bili',account_label:'B站账号',conversation_kind:'comment',enabled:true,read_authorized:true,
       send_configured:false,secret_state:'AVAILABLE',state:'PLATFORM_MESSAGE_PREEXISTED_NO_SEND'}],
    nanalink:{schema_version:1,sessions:[{platform:'qq',channel_id:'primary',
      health:{connection:'DISCONNECTED',login:'UNKNOWN',receive:'NOT_OBSERVED',error:'ACCOUNT_MISMATCH'},capabilities:[]}]}})}));
  await open(page,'devices');
  await expect(page.getByText('连接已断开 · 还未收到事件 · 账号不匹配，请检查连接账号',{exact:true})).toBeVisible();
  await expect(page.getByText('平台已有相同内容，本次未发送',{exact:true})).toBeVisible();
  await noHorizontalOverflow(page);
});

test('NanaLink phone warns when recall did not withdraw memory',async({page})=>{
  const state=await installMock(page);state.capabilities={platform_configuration_write:true};
  await page.route(`**${API}platform/status`,route=>route.fulfill({status:200,json:envelope(state,{
    configuration_revision:4,channels:[{platform:'qq',channel_id:'primary',account_label:'账号尾号 0042',
      conversation_kind:'private',enabled:true,read_authorized:true,send_configured:false,secret_state:'AVAILABLE',state:'NOT_OBSERVED'}],
    nanalink:{schema_version:1,sessions:[{platform:'qq',channel_id:'primary',
      health:{connection:'CONNECTED',login:'AUTHENTICATED',receive:'HEALTHY',error:'RECALL_NOT_WITHDRAWN'},capabilities:[]}]}})}));
  await open(page,'devices');
  await expect(page.getByText('会话已连接 · 事件接收正常 · 检测到消息撤回，相关记忆如已保存不会自动撤销，请检查',{exact:true})).toBeVisible();
  await noHorizontalOverflow(page);
});

test('NanaLink phone can confirm a pause after an uncertain connector operation', async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {platform_configuration_write: true};
  state.roles = ['READER', 'HOST_ADMIN'];
  const writes: Array<Record<string, unknown>> = [];
  let uncertain = true;
  await page.route(`**${API}platform/status`, route => route.fulfill({status: 200, json: envelope(state, {
    configuration_revision: 4,
    channels: [{platform: 'qq', channel_id: 'primary', account_label: '账号尾号 0042', conversation_kind: 'private',
      enabled: true, read_authorized: true, send_configured: false, secret_state: 'AVAILABLE', state: 'NOT_OBSERVED'}],
    nanalink: {schema_version: 1, sessions: [{platform: 'qq', channel_id: 'primary',
      health: {connection: 'DISCONNECTED', login: 'UNKNOWN', receive: 'NOT_OBSERVED'}, capabilities: [],
      management: {revision: uncertain ? 8 : 9, current: '1.0.0', previous: '0.9.0', installed: true,
        enabled: false, uncertain, persistent: true, approved_versions: ['0.9.0', '1.0.0']}}]},
  })}));
  await page.route(`**${API}platform/adapters`, async route => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    writes.push(body);
    uncertain = false;
    state.revision++;
    await route.fulfill({status: 200, json: envelope(state, {state: 'VERIFIED', receipt_id: body.idempotency_key})});
  });

  await open(page, 'devices');
  await page.getByText('管理此连接器 · 1.0.0', {exact: true}).click();
  const confirm = page.getByRole('button', {name: '核对并保持暂停'});
  await expect(confirm).toBeVisible();
  await expect(page.getByRole('button', {name: '恢复已授权连接器'})).toHaveCount(0);
  await expect(page.getByRole('button', {name: '回退上一版本'})).toHaveCount(0);
  expect(writes).toHaveLength(0);
  await confirm.click();
  await expect(page.getByRole('button', {name: '恢复已授权连接器'})).toBeEnabled();
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({operation: 'DISABLE', management_revision: 8, configuration_revision: 4, version: null});
  await noHorizontalOverflow(page);
});

for (const delayedPreWrite of [false, true]) test(`NanaLink phone requires a fresh connector status before further changes (delayed pre-write read: ${delayedPreWrite})`, async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {platform_configuration_write: true};
  state.roles = ['READER', 'HOST_ADMIN'];
  const writes: Array<Record<string, unknown>> = [];
  let statusAvailable = true;
  let paused = false;
  let holdNextRead = false;
  let releaseRead: (() => void) | undefined;
  await page.route(`**${API}platform/status`, async route => {
    if (!statusAvailable) return route.fulfill({status: 503});
    const snapshot = envelope(state, {
      configuration_revision: 4,
      channels: [{platform: 'qq', channel_id: 'primary', account_label: '账号尾号 0042', conversation_kind: 'private',
        enabled: true, read_authorized: true, send_configured: false, secret_state: 'AVAILABLE', state: 'NOT_OBSERVED'}],
      nanalink: {schema_version: 1, sessions: [{platform: 'qq', channel_id: 'primary',
        health: {connection: 'DISCONNECTED', login: 'UNKNOWN', receive: 'NOT_OBSERVED'}, capabilities: [],
        management: {revision: paused ? 9 : 8, current: '1.0.0', previous: null, installed: true,
          enabled: false, uncertain: !paused, persistent: true, approved_versions: ['1.0.0']}}]},
    });
    if (holdNextRead) {
      holdNextRead = false;
      await new Promise<void>(resolve => { releaseRead = resolve; });
    }
    await route.fulfill({status: 200, json: snapshot});
  });
  await page.route(`**${API}platform/adapters`, async route => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    writes.push(body);
    paused = true;
    statusAvailable = false;
    await route.abort();
  });

  await open(page, 'devices');
  await page.getByText('管理此连接器 · 1.0.0', {exact: true}).click();
  const confirm = page.getByRole('button', {name: '核对并保持暂停'});
  if (delayedPreWrite) {
    holdNextRead = true;
    await page.getByRole('button', {name: '刷新连接状态'}).click();
    await expect.poll(() => Boolean(releaseRead)).toBe(true);
  }
  await confirm.click();
  await expect(page.getByText('连接器状态尚未读取，请刷新连接状态。', {exact: true})).toBeVisible();
  if (delayedPreWrite) {
    const delivered = page.waitForResponse(response => response.url().endsWith('/platform/status') && response.ok());
    releaseRead!();
    await (await delivered).finished();
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  }
  await expect(confirm).toHaveCount(0);
  await expect(page.getByRole('button', {name: '恢复已授权连接器'})).toHaveCount(0);
  await page.getByRole('button', {name: '刷新连接状态'}).click();
  await expect(page.getByRole('button', {name: '刷新连接状态'})).toBeEnabled();
  await expect(confirm).toHaveCount(0);
  expect(writes).toHaveLength(1);

  statusAvailable = true;
  await page.getByRole('button', {name: '刷新连接状态'}).click();
  await expect(page.getByRole('button', {name: '恢复已授权连接器'})).toBeEnabled();
  await expect(page.getByText('连接器状态尚未读取，请刷新连接状态。', {exact: true})).toHaveCount(0);
  expect(writes).toHaveLength(1);
  await noHorizontalOverflow(page);
});

test("SYNTHETIC changing the primary model keeps route limits and ordered fallbacks", async ({page}) => {
  const state=await installMock(page);state.capabilities={provider_configuration_write:true};
  const provider={...providerSettings.providers[0],provider_profile_id:"provider.local"};
  const models=["model.old","model.next","model.fallback"].map(id=>({
    ...providerSettings.models[0],model_profile_id:id,remote_model_id:id,provider_profile_id:provider.provider_profile_id,
  }));
  const limits={permitted_privacy:["PUBLIC"],timeout_ceiling_ms:185000,cost_ceiling:0,
    context_ceiling:4096,output_ceiling:384,enabled:false};
  const settings={...providerSettings,providers:[provider],models,routes:[{
    operation:"COGNITION",primary_model_profile_id:"model.old",
    fallback_model_profile_ids:["model.next","model.fallback"],...limits,
  }]};
  const sent:unknown[]=[];
  await page.route(`**${API}views/settings`,route=>route.fulfill({status:200,json:envelope(state,
    {...viewData(state,"settings"),provider_settings:settings})}));
  await page.route(`**${API}providers/commands`,route=>{
    const body=route.request().postDataJSON();sent.push(body.command);
    return route.fulfill({status:200,json:envelope(state,{receipt_id:body.client_request_id,state:"VERIFIED",
      dispatch_happened:true,result:{configuration_revision:settings.revision+1}})});
  });
  await open(page,"models");
  const card=page.locator(".v3-capability-card").filter({has:page.getByRole("heading",{name:"文本与推理"})});
  await card.getByText("准备路由调整",{exact:true}).click();
  await card.getByLabel("文本与推理 Primary").selectOption("model.next");
  await expect(card.getByRole("button",{name:"移除备用模型 model.fallback"})).toBeVisible();
  await card.getByRole("button",{name:"应用此路由"}).click();
  await expect.poll(()=>sent).toEqual([{operation:"SET_CAPABILITY_ROUTE",expected_revision:settings.revision,route:{
    operation:"COGNITION",primary_model_profile_id:"model.next",fallback_model_profile_ids:["model.fallback"],...limits,
  }}]);
});

test("SYNTHETIC model catalog: explicit continuation respects cooldown and native provider draft", async ({page}) => {
  await page.clock.install();
  const state=await installMock(page);
  state.catalogEnabled=true;state.catalogPaged=true;state.catalogNative=true;
  state.capabilities={provider_model_discovery:true,provider_configuration_write:true};
  await open(page,"models");
  const catalog=page.getByLabel("读取服务商模型");
  await catalog.getByRole("button",{name:/读取 .* 模型/}).click();
  await expect(catalog.getByRole("combobox")).toContainText("native.first");
  const next=catalog.getByRole("button",{name:/下一批模型/});
  await expect(next).toBeDisabled();
  expect(state.catalogAfterIds).toEqual([""]);
  await page.clock.runFor(1100);
  await expect(next).toBeEnabled();
  expect(state.catalogAfterIds).toEqual([""]);
  await next.click();
  await expect(catalog.getByRole("combobox")).toContainText("native.second");
  await expect(next).toHaveCount(0);
  expect(state.catalogAfterIds).toEqual(["","native.first"]);
  await catalog.getByRole("combobox").selectOption("native.second");
  await expect(page.getByLabel("远端 Model ID",{exact:true})).toHaveValue("native.second");
  await expect(page.getByText(/ANTHROPIC。草稿尚未验证/)).toBeVisible();
  expect(state.requests.filter(r=>r.method!=="GET")).toEqual([]);
  await noHorizontalOverflow(page);
});


test("SYNTHETIC model catalog: a legacy bridge that drops continuation cannot fake a next batch", async ({page}) => {
  await page.clock.install();
  const state=await installMock(page);
  state.catalogEnabled=true;state.catalogPaged=true;state.catalogNative=true;state.catalogMissingEcho=true;
  state.capabilities={provider_model_discovery:true,provider_configuration_write:true};
  await open(page,"models");
  const catalog=page.getByLabel("读取服务商模型");
  await catalog.getByRole("button",{name:/读取 .* 模型/}).click();
  await expect(catalog.getByRole("combobox")).toContainText("native.first");
  await page.clock.runFor(1100);
  await catalog.getByRole("button",{name:/下一批模型/}).click();
  await expect(page.getByText("当前客户端暂不支持目录续页，请更新客户端或手动填写模型名称。",{exact:true})).toBeVisible();
  await expect(catalog.getByRole("combobox")).toContainText("native.first");
  await expect(catalog.getByRole("combobox")).not.toContainText("native.second");
  expect(state.catalogAfterIds).toEqual(["","native.first"]);
  expect(state.requests.filter(r=>r.method!=="GET")).toEqual([]);
  await noHorizontalOverflow(page);
});

test('SYNTHETIC model catalog: compatible selection keeps explicit visual intent',async({page})=>{
  const state=await installMock(page);state.catalogEnabled=true;
  state.capabilities={provider_model_discovery:true,provider_configuration_write:true};
  await open(page,'models');
  await page.getByRole('button',{name:'添加供应商草稿',exact:true}).click();
  const draft=page.getByLabel('供应商配置草稿',{exact:true});
  await draft.getByRole('combobox',{name:'用途',exact:true}).selectOption('VISION');
  const catalog=page.getByLabel('读取服务商模型');
  await catalog.getByRole('button',{name:/读取 .* 模型/}).click();
  await catalog.getByRole('combobox').selectOption('catalog.new');
  await expect(draft.getByRole('combobox',{name:'用途',exact:true})).toHaveValue('VISION');
  await expect(draft.getByLabel('远端 Model ID',{exact:true})).toHaveValue('catalog.new');
  expect(state.requests.filter(row=>row.method!=='GET')).toEqual([]);
  await noHorizontalOverflow(page);
});

test('SYNTHETIC live product uses neutral language for an existing subject', async ({page}) => {
  await installMock(page);
  await open(page,'home');
  await expect(page.locator('main')).toContainText('生活仍由主体自主决定');
  await expect(page.locator('main')).toContainText('主体的世界');
  await go(page,'world');
  await expect(page.locator('main')).toContainText('正在留意的世界');
  await expect(page.getByRole('button',{name:'聊聊这个方向'})).toBeVisible();
  await page.getByRole('button',{name:'退出并清除本机视图'}).click();
  await expect(page.locator('main')).toContainText('继续交流的一扇窗口');
  await expect(page.locator('main')).not.toContainText('通往她的新窗口');
  await noHorizontalOverflow(page);
});

test('SYNTHETIC live avatar preference is consistent and preserves explicit choice', async ({page}) => {
  await installMock(page);await open(page,'home');
  await expect(page.getByRole('img',{name:'原创静态形象'})).toHaveCount(0);
  await go(page,'chat');
  await expect(page.getByRole('img',{name:'原创静态形象'})).toHaveCount(0);
  await expect(page.getByRole('img',{name:'默认主体图标'}).first()).toBeVisible();
  await go(page,'settings');
  const toggle=page.getByRole('checkbox',{name:'显示角色'});
  await expect(toggle).not.toBeChecked();await toggle.check();
  await go(page,'room','home');await expect(page.locator('.v4-room-avatar')).toBeVisible();
  await go(page,'chat');await expect(page.getByRole('img',{name:'原创静态形象'}).first()).toBeVisible();
  await page.reload();await expect(page.locator('main')).toHaveAttribute('data-subject-id',SUBJECT);
  await expect(page.getByRole('img',{name:'原创静态形象'}).first()).toBeVisible();
  await go(page,'settings');await expect(toggle).toBeChecked();await toggle.uncheck();
  await go(page,'room','home');await expect(page.locator('.v4-room-avatar')).toHaveCount(0);
  await go(page,'chat');await expect(page.getByRole('img',{name:'原创静态形象'})).toHaveCount(0);
  await noHorizontalOverflow(page);
});

test('SYNTHETIC existing explicit avatar choice remains enabled', async ({page}) => {
  await page.addInitScript(()=>localStorage.setItem('nana-space.preferences.v1',JSON.stringify({avatar:true})));
  await installMock(page);await open(page,'chat');
  await expect(page.getByRole('img',{name:'原创静态形象'}).first()).toBeVisible();
});

test('SYNTHETIC window name is local, persists, and leaves subject identity unchanged',async({page})=>{
  const state=await installMock(page);await open(page,'settings');
  const name=page.getByLabel('窗口名称');
  await expect(name).toHaveValue('Nana Space');
  const chosen='我的个人主体空间示例名称'.repeat(2);
  await name.fill(chosen);await name.blur();
  await expect(page).toHaveTitle(chosen);
  await expect(page.locator('aside.live-nav')).toHaveAttribute('aria-label',`${chosen} 页面`);
  await expect(page.locator('main')).toHaveAttribute('data-subject-id',SUBJECT);
  await noHorizontalOverflow(page);
  // Simulate an older client rewriting the legacy preferences object.
  await page.evaluate(()=>localStorage.setItem('nana-space.preferences.v1',JSON.stringify({avatar:true,theme:'system'})));
  await page.reload();await expect(page.locator('main')).toHaveAttribute('data-subject-id',SUBJECT);
  await expect(name).toHaveValue(chosen);await expect(page).toHaveTitle(chosen);
  await name.fill('');await name.blur();await expect(name).toHaveValue('Nana Space');
  await expect(page).toHaveTitle('Nana Space');
  expect(state.requests.filter(r=>r.method!=='GET')).toEqual([]);
});

test('SYNTHETIC unavailable name storage is reported and does not block the page',async({page})=>{
  await page.addInitScript(()=>{
    const original=Storage.prototype.setItem;
    Storage.prototype.setItem=function(key,value){
      if(key==='nana-space.window-name.v1')throw new DOMException('unavailable','QuotaExceededError');
      return original.call(this,key,value);
    };
  });
  await installMock(page);await open(page,'settings');
  const name=page.getByLabel('窗口名称');await name.fill('本次窗口');
  await expect(page).toHaveTitle('本次窗口');
  await expect(page.getByText('本地保存不可用，名称只在当前页面有效。')).toBeVisible();
  await page.reload();await expect(page.locator('main')).toHaveAttribute('data-subject-id',SUBJECT);
  await expect(name).toHaveValue('Nana Space');
});

test("Saved model route with a lost response guides the user to its original receipt", async ({page}) => {
  const state = await installMock(page);
  state.capabilities = {provider_configuration_write: true, provider_candidate_readiness: true};
  const saved = structuredClone(providerSettings);
  const model = {...saved.models[0], model_profile_id: "model.candidate", remote_model_id: "fixture-candidate"};
  saved.models.push(model);
  let requestId = "", writes = 0, queries = 0;
  await page.route(`**${API}views/settings`, route => route.fulfill({json: envelope(state,
    {...viewData(state, "settings"), provider_settings: saved})}));
  await page.route(`**${API}providers/candidate-readiness?*`, route => {
    const candidate = {provider_profile_id: model.provider_profile_id, model_profile_id: model.model_profile_id,
      configuration_revision: saved.revision};
    return route.fulfill({json: envelope(state, {candidate, configuration_revision: saved.revision,
      network_calls: 0, dispatch_happened: false, state: "READY_LOCAL_GATES",
      route: {...candidate, config_revision: saved.revision, selection: "EXACT_MODEL"}})});
  });
  await page.route(`**${API}providers/commands`, route => {
    const request = route.request().postDataJSON();
    expect(request.command).toMatchObject({operation: "SET_CAPABILITY_ROUTE",
      route: {primary_model_profile_id: model.model_profile_id}});
    requestId = request.client_request_id;
    writes++;
    return route.abort("failed");
  });
  await page.route(`**${API}receipts/*`, route => {
    expect(new URL(route.request().url()).pathname).toBe(API + "receipts/" + requestId);
    queries++;
    return route.fulfill({json: envelope(state, {receipt_id: requestId, operation: "PROVIDER_CONFIGURATION",
      state: "REJECTED", dispatch_happened: false, error: "PROVIDER_CONFIG_REVISION_CONFLICT", result: {}})});
  });
  await open(page, "models");
  await page.getByRole("button", {name: "模型库", exact: true}).click();
  const card = page.locator(".v3-provider-list > section").filter({
    has: page.getByRole("heading", {name: model.remote_model_id, exact: true}),
  });
  await card.getByRole("button", {name: "预检为默认对话模型", exact: true}).click();
  await card.getByRole("button", {name: "设为默认对话模型", exact: true}).click();
  const receipt = page.getByRole("region", {name: "待核验宿主操作", exact: true});
  await expect.poll(() => requestId).not.toBe("");
  await expect(receipt).toContainText(requestId);
  await expect(page.locator(".v3-toast")).toContainText("模型配置结果待确认。请在「待核验宿主操作」查询原回执");
  expect(writes).toBe(1);
  expect(queries).toBe(0);
  await receipt.getByRole("button", {name: "核验宿主回执", exact: true}).click();
  await expect.poll(() => queries).toBe(1);
  await expect(page.getByText("最近操作 · 未执行", {exact: true})).toBeVisible();
  await expect(page.getByRole("region", {name: "对话模型运行状态"})).toContainText("已保存的默认模型：fixture-text");
  expect(writes).toBe(1);
  expect(queries).toBe(1);
});

test("Memory reconnect separates a failed projection from confirmed empty records", async ({page}) => {
  const state = await installMock(page);
  let phase: "initial" | "offline" | "degraded" | "empty" = "initial";
  let failedMemoryReads = 0;
  await page.route(`**${API}bootstrap`, route => phase === "offline" ? route.abort("failed") : route.fallback());
  await page.route(`**${API}views/memories`, route => {
    if (phase === "degraded") {
      failedMemoryReads++;
      return route.abort("failed");
    }
    if (phase === "empty") {
      return route.fulfill({status: 200, json: {
        ...envelope(state, {...viewData(state, "memories"), items: [], memories: []}), coverage: "NO_DATA",
      }});
    }
    return route.fallback();
  });
  const reconnect = () => page.evaluate(() => window.dispatchEvent(new Event("online")));
  const memoryStatus = page.getByRole("region", {name: "记忆读取状态", exact: true});
  const empty = page.getByText(/当前授权范围没有可展示的记忆/);
  await open(page, "memories");
  await expect(page.getByText(MEMORY_A, {exact: true})).toBeVisible();

  phase = "offline";
  await reconnect();
  const alert = page.locator(".v3-error");
  await expect(alert).toContainText("连接已断开");
  await expect(page.getByText(MEMORY_A, {exact: true})).toHaveCount(0);

  phase = "degraded";
  state.privacyScope = ["PUBLIC"];
  state.run = "c".repeat(32);
  await reconnect();
  await expect.poll(() => failedMemoryReads).toBeGreaterThan(0);
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", SUBJECT);
  await expect(memoryStatus.getByRole("status")).toHaveText("已核对同一主体的连接，当前记忆尚未核实。请重新读取记忆。");
  await expect(alert).toHaveCount(0);
  await expect(empty).toHaveCount(0);
  await expect(page.getByText(MEMORY_A, {exact: true})).toHaveCount(0);
  await expect(page.getByRole("button", {name: "写一条备注", exact: true})).toHaveCount(0);

  phase = "empty";
  await memoryStatus.getByRole("button", {name: "重新读取记忆", exact: true}).tap();
  await expect(memoryStatus).toHaveCount(0);
  await expect(empty).toBeVisible();
  await expect(page.getByText("0 条可见记忆", {exact: true})).toBeVisible();
  await expect(page.getByText(MEMORY_A, {exact: true})).toHaveCount(0);
  expect(state.requests.filter(({method}) => method !== "GET")).toEqual([]);
});
