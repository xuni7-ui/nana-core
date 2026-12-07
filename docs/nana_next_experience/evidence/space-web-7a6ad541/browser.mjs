import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile, readdir } from "node:fs/promises";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const [targetPath, webRoot, webProject] = process.argv.slice(2);
const target = JSON.parse(await readFile(targetPath, "utf8"));
const origin = new URL(target.origin);
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(origin.protocol, "https:");
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
assert.equal(target.source_commit, "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24");
const { chromium, expect } = createRequire(resolve(webProject, "package.json"))("@playwright/test");
const api = path => origin.origin + "/api/nana-space/v2/" + path;
const digest = data => createHash("sha256").update(data).digest("hex");
const viewport = {width: 390, height: 844};
const browser = await chromium.launch({
  executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"],
});

try {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, isMobile: true, hasTouch: true, viewport, serviceWorkers: "block",
  });
  await context.route("**/*", route => new URL(route.request().url()).origin === origin.origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  const liveFile = (await readdir(join(webRoot, "assets"))).find(name => /^LiveSpace-.+\.js$/.test(name));
  assert.ok(liveFile);
  const livePath = "assets/" + liveFile;
  const liveResponse = page.waitForResponse(response => response.url() === origin.origin + "/" + livePath);
  const html = await page.goto(origin.origin + "/index.html?source=live#models");
  const servedSha256 = {};
  for (const [path, response] of [["index.html", html], [livePath, await liveResponse]]) {
    assert.equal(response.status(), 200);
    const sha = digest(await response.body());
    assert.equal(sha, digest(await readFile(join(webRoot, path))));
    servedSha256[path] = sha;
  }

  const configured = [];
  const writes = [];
  const receiptReads = [];
  page.on("request", req => {
    if (req.method() === "POST" && req.url().startsWith(api("")))
      writes.push(req.url().slice(api("").length));
    if (req.method() === "GET" && req.url().startsWith(api("receipts/")))
      receiptReads.push(req.url().slice(api("receipts/").length));
  });
  await page.route(api("providers/commands"), async route => {
    const {command, idempotency_key: id} = route.request().postDataJSON();
    const expected = ["UPSERT_PROVIDER", "UPSERT_MODEL"][configured.length];
    assert.equal(command.operation, expected);
    const response = await route.fetch({maxRedirects: 0});
    assert.equal(response.status(), 200);
    const {data} = await response.json();
    assert.equal(data.receipt_id, id);
    assert.equal(data.state, "VERIFIED");
    assert.equal(data.result.network_calls, 0);
    configured.push({id, command});
    // Model write reaches the real BFF. Drop only its response to the browser.
    return expected === "UPSERT_MODEL" ? route.abort("failed") : route.fulfill({response});
  });
  const read = async path => {
    const response = await page.request.get(api(path));
    assert.equal(response.status(), 200);
    const envelope = await response.json();
    assert.equal(envelope.subject_id, target.subject_id);
    return envelope.data;
  };

  await page.getByLabel("Subject ID", {exact: true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact: true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name: "安全连接", exact: true}).tap();
  const wizard = page.getByRole("region", {name: "模型配置向导", exact: true});
  const save = wizard.getByRole("button", {name: "保存模型配置", exact: true});
  await expect(save).toBeEnabled();
  const before = (await read("views/settings")).provider_settings;
  const defaultModel = (await read("bootstrap")).provider.readiness.route.remote_model_id;
  assert.equal(defaultModel, "fixture-route-old");
  const remoteModel = "fixture-recovery-candidate";
  await wizard.getByRole("combobox", {name: "服务商", exact: true}).selectOption("compatible");
  await wizard.getByLabel("API 地址", {exact: true}).fill("https://provider-fixture.invalid/v1");
  await wizard.getByLabel("模型名称", {exact: true}).fill(remoteModel);
  await save.tap();
  const verify = wizard.getByRole("button", {name: "核验并继续配置", exact: true});
  await expect(verify).toBeEnabled();
  await page.evaluate(() => { location.hash = "home"; });
  await expect(wizard).toHaveCount(0);
  await page.evaluate(() => { location.hash = "models"; });
  await expect(verify).toBeEnabled();
  const status = wizard.getByRole("status");
  await expect(status).toContainText("供应商已保存。模型保存结果待确认。");
  await expect(status).toContainText("尚未切换默认模型。");
  assert.deepEqual(receiptReads, []);
  const [provider, pending] = configured;
  const providerId = provider.command.provider.provider_profile_id;
  const modelId = pending.command.model.model_profile_id;
  assert.equal(pending.command.model.provider_profile_id, providerId);
  const writeCountBeforeVerify = writes.length;
  const checked = page.waitForResponse(response => response.url() === api("receipts/" + pending.id));
  await verify.tap();
  const response = await checked;
  assert.equal(response.status(), 200);
  const {data: receipt} = await response.json();
  assert.equal(receipt.state, "VERIFIED");
  assert.equal(receipt.operation, "PROVIDER_CONFIGURATION");
  assert.equal(receipt.receipt_id, pending.id);
  await expect(status).toContainText("供应商与模型已保存");
  assert.deepEqual(receiptReads, [pending.id]);
  assert.deepEqual(writes, ["session", "providers/commands", "providers/commands"]);
  const after = (await read("views/settings")).provider_settings;
  assert.equal(after.revision, before.revision + 2);
  assert.equal(receipt.result.configuration_revision, after.revision);
  assert.equal(after.providers.filter(row => row.provider_profile_id === providerId).length, 1);
  assert.equal(after.models.filter(row => row.model_profile_id === modelId
    && row.provider_profile_id === providerId && row.remote_model_id === remoteModel).length, 1);
  assert.deepEqual(after.routes, before.routes);
  assert.equal((await read("bootstrap")).provider.readiness.route.remote_model_id, defaultModel);
  console.log(JSON.stringify({
    viewport, served_sha256: servedSha256, fixture: "packaged-core-original-https-bff",
    recovery: {
      provider_saved: true, model_response_dropped: true, pending_status_after_return: true,
      same_receipt: true, receipt_state: receipt.state, receipt_reads: receiptReads.length,
      command_writes: configured.map(entry => entry.command.operation),
      extra_writes_after_verify: writes.length - writeCountBeforeVerify, default_route_unchanged: true,
    },
  }, null, 2));
} finally {
  await browser.close();
}
