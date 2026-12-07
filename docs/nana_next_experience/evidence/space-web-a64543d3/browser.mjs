import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile, readdir } from "node:fs/promises";
import { createRequire } from "node:module";
import { basename, dirname, join, resolve } from "node:path";
import { promisify } from "node:util";

const [targetPath, webRoot, webProject, python] = process.argv.slice(2);
const target = JSON.parse(await readFile(targetPath, "utf8"));
const origin = new URL(target.origin);
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(origin.protocol, "https:");
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
assert.equal(target.synthetic_sequence_qualification, true);
assert.equal(target.synthetic_continuation_qualification, false);
const { chromium, expect } = createRequire(resolve(webProject, "package.json"))("@playwright/test");
const api = path => origin.origin + "/api/nana-space/v2/" + path;
const digest = data => createHash("sha256").update(data).digest("hex");
const changeRoute = enabled => promisify(execFile)(python, ["-B", "-c", `
import json, sys
from pathlib import Path
from nana_core.continuity.provider_config import ProviderCommand, ProviderConfigService, ProviderConfigurationAuthority
home = Path(sys.argv[1]) / "home"
marker = json.loads((home / "nana-space-development.json").read_text())
assert marker["realm"] == "OWNED_DEVELOPMENT_ONLY" and marker["production"] is False
assert marker["identity_id"] == sys.argv[2]
enabled = sys.argv[3] == "true"
authority = ProviderConfigurationAuthority()
# The existing dev fixture holds a projection copy and a live router copy.
for name in ("providers.json", "test-providers.json"):
    service = ProviderConfigService(home / name, authority)
    old = service.load()
    assert len(old.providers) == len(old.models) == len(old.routes) == 1
    provider, route = old.providers[0], old.routes[0]
    assert provider.protocol == "SYNTHETIC_LOOPBACK" and provider.base_url.startswith("http://127.0.0.1:")
    assert provider.secret_ref is None and route.operation == "COGNITION" and route.enabled != enabled
    service.update(ProviderCommand(operation="SET_CAPABILITY_ROUTE", expected_revision=old.revision,
        route=route.model_copy(update={"enabled": enabled})), authority)
`, dirname(targetPath), target.subject_id, String(enabled)]);

const browser = await chromium.launch({executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"]});
try {
  const context = await browser.newContext({ignoreHTTPSErrors: true, isMobile: true, hasTouch: true,
    viewport: {width: 390, height: 844}, serviceWorkers: "block"});
  await context.route("**/*", route => new URL(route.request().url()).origin === origin.origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  const nav = page.getByRole("navigation", {name: "移动端导航", exact: true});
  const asset = "/assets/" + (await readdir(join(webRoot, "assets"))).find(name => /^LiveSpace-.+\.js$/.test(name));
  const loaded = page.waitForResponse(response => response.url() === origin.origin + asset);
  const posts = [];
  page.on("request", request => {
    if (request.method() === "POST" && request.url().startsWith(api("")))
      posts.push(new URL(request.url()).pathname.split("/v2/")[1]);
  });
  const html = await page.goto(origin.origin + "/index.html?source=live#chat");
  const live = await loaded;
  const checkedAssets = {};
  for (const [name, response] of [["index.html", html], [asset.slice(1), live]]) {
    assert.equal(response.status(), 200);
    const sha = digest(await response.body());
    assert.equal(sha, digest(await readFile(join(webRoot, name))));
    checkedAssets[name] = sha;
  }
  await page.getByLabel("Subject ID", {exact: true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact: true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name: "安全连接", exact: true}).tap();
  const composer = page.getByLabel("输入消息", {exact: true});
  const send = page.getByRole("button", {name: "发送", exact: true});
  await expect(send).toBeDisabled();
  await expect(page.locator("main")).toHaveAttribute("data-subject-id", target.subject_id);
  await page.getByRole("button", {name: "逐字回复 · 开", exact: true}).tap();
  const read = async path => {
    const response = await page.request.get(api(path));
    assert.equal(response.status(), 200);
    return response.json();
  };
  const initial = await read("bootstrap");
  assert.equal(initial.data.provider.readiness.state, "READY_LOCAL_GATES");
  const model = initial.data.provider.readiness.route.remote_model_id;

  // Make the actual config change after the send precheck and before the first POST reaches BFF.
  await page.route(api("messages"), async route => {
    await changeRoute(false);
    await route.continue();
  }, {times: 1});
  const sendDraft = async () => {
    const arrived = page.waitForResponse(response => response.url() === api("messages")
      && response.request().method() === "POST");
    await send.tap();
    const response = await arrived;
    assert.equal(response.status(), 200);
    const request = response.request().postDataJSON();
    const envelope = await response.json();
    assert.equal(envelope.data.receipt_id, request.idempotency_key);
    return {envelope, request};
  };
  const draft = "SYNTHETIC 我想继续刚才的话题。";
  await composer.fill(draft);
  const denied = await sendDraft();
  assert.equal(denied.envelope.data.state, "REJECTED");
  assert.equal(denied.envelope.data.dispatch_happened, false);
  assert.equal(denied.envelope.data.error, "PROFILE_DISABLED");
  const deniedReceipt = await read("receipts/" + denied.envelope.data.receipt_id);
  assert.deepEqual(deniedReceipt.data, denied.envelope.data);
  await expect(composer).toHaveValue(draft);
  await expect(page.getByRole("status").filter({hasText: "上次发送未提交"})).toContainText("当前模型或供应商已暂停");
  await page.getByRole("button", {name: "查看模型设置", exact: true}).tap();
  const settings = page.getByRole("region", {name: "对话模型运行状态", exact: true});
  await expect(settings).toContainText("已保存的默认模型：" + model);
  await expect(settings).toContainText("当前模型或供应商已暂停");
  await changeRoute(true);
  await nav.getByRole("button", {name: "聊天", exact: true}).tap();
  await expect(composer).toBeEditable();
  await expect(composer).toHaveValue(draft);
  assert.deepEqual(posts, ["session", "messages"]);

  const sent = await sendDraft();
  const checked = await read("receipts/" + sent.envelope.data.receipt_id);
  assert.equal(checked.data.state, "VERIFIED");
  assert.equal(checked.data.dispatch_happened, true);
  assert.equal(checked.data.result.route.returned_model_id, model);
  assert.deepEqual(checked.data, sent.envelope.data);
  for (const field of ["subject_id", "lineage_binding", "owner_epoch", "run_generation", "session_generation"])
    assert.ok([deniedReceipt, sent.envelope, checked].every(response => response[field] === initial[field]), field);
  assert.equal(sent.request.text, denied.request.text);
  assert.equal(sent.request.thread_id, denied.request.thread_id);
  assert.notEqual(sent.request.idempotency_key, denied.request.idempotency_key);
  const result = checked.data.result;
  assert.ok(["usage", "input_tokens", "output_tokens", "actual_cost_micro"].every(field =>
    !Object.hasOwn(result, field) && !Object.hasOwn(result.route, field)));
  await expect(page.getByRole("log", {name: "当前会话"})).toContainText("SYNTHETIC individual original response");
  await page.getByRole("button", {name: "回复用模", exact: true}).tap();
  const notice = page.getByRole("status").filter({hasText: "最近一条回复使用"});
  await expect(notice).toContainText("最近一条回复使用 " + model);
  await expect(notice).toContainText("本条实际用量和费用未知");
  assert.deepEqual(posts, ["session", "messages", "messages"]);
  console.log(JSON.stringify({
    viewport: page.viewportSize(), served_sha256: checkedAssets, original_gateway_responses: true,
    prior_bootstrap_readiness: initial.data.provider.readiness.state,
    original_rejected_receipt: {state: deniedReceipt.data.state, reason: deniedReceipt.data.error, dispatched: false},
    same_subject_session_and_thread: true, original_draft_retained: true, automatic_resends: 0,
    browser_provider_writes: 0, user_message_posts: 2, newly_dispatched_messages: 1,
    original_followup_receipt: {state: checked.data.state, returned_model_id: model, usage_or_actual_fee_available: false},
    reply_model_and_unknown_usage_visible: true,
  }, null, 2));
} finally {
  await browser.close();
}
