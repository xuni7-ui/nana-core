import assert from "node:assert/strict";
import {createHash, randomUUID} from "node:crypto";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {basename, join, resolve} from "node:path";

const {chromium, request, expect} = createRequire(resolve(process.env.NANA_SPACE_APP, "package.json"))("@playwright/test");
const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET, "utf8"));
const origin = new URL(target.origin);
const api = "/api/nana-space/v2/";
assert.equal(origin.protocol, "https:");
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
const savedId = "fixture.saved";
const savedAddress = "https://catalog.example/v1";
const secret = "SYNTHETIC_" + randomUUID();
const client = await request.newContext({ignoreHTTPSErrors: true, maxRedirects: 0});
const browser = await chromium.launch({
  executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"],
});
try {
  const parse = async response => {
    assert.equal(response.status(), 200);
    const data = await response.text();
    assert.ok(!data.includes(secret), "Fixture credential must not appear in a response");
    return JSON.parse(data);
  };
  const post = (path, data, headers) => client.post(origin.origin + api + path, {data, headers});
  const device = await parse(await post("device/login", {
    password: "TEST_ONLY_NOT_SECRET_web_password", device_name: "隔离配套准备",
  }));
  const session = await parse(await post("session/native", {
    device_id: device.device_id, refresh_token: device.refresh_token, subject_id: target.subject_id,
  }));
  const headers = {Authorization: "Bearer " + session.access_token};
  const get = async path => parse(await client.get(origin.origin + api + path, {headers}));
  const settings = async () => (await get("views/settings")).data.provider_settings;
  const credentials = async () => (await get("providers/credentials")).data;
  async function writeEnvelope() {
    const bootstrap = await get("bootstrap");
    const id = randomUUID();
    return {client_request_id: id, idempotency_key: id, run_generation: bootstrap.run_generation,
      owner_epoch: bootstrap.owner_epoch, expected_revision: bootstrap.revision};
  }

  // Set up a synthetic saved provider and in-memory credential through the
  // original authenticated host paths before observing browser actions.
  const created = await parse(await post("providers/commands", {
    ...(await writeEnvelope()),
    command: {operation: "UPSERT_PROVIDER", expected_revision: (await settings()).revision,
      provider: {provider_profile_id: savedId, display_name: "SYNTHETIC Saved Provider",
        protocol: "OPENAI_COMPATIBLE_CHAT", locality: "REMOTE", base_url: savedAddress,
        secret_ref: "fixture.saved-key", enabled: true}},
  }, headers));
  assert.equal(created.data.state, "VERIFIED");
  const saved = (await settings()).providers.find(provider => provider.provider_profile_id === savedId);
  assert.equal(saved.base_url, savedAddress);
  const binding = await parse(await post("providers/credential", {
    ...(await writeEnvelope()), provider_profile_id: savedId, profile_revision: saved.revision, credential: secret,
  }, headers));
  assert.equal(binding.data.state, "BOUND_IN_HOST_MEMORY");
  const before = await settings();
  const beforeCredentials = await credentials();
  assert.equal(beforeCredentials.profiles.find(provider => provider.provider_profile_id === savedId).secret_state, "AVAILABLE");

  const context = await browser.newContext({ignoreHTTPSErrors: true, isMobile: true, hasTouch: true,
    viewport: {width: 390, height: 480}, serviceWorkers: "block"});
  const unexpected = [];
  const sensitiveAttempts = [];
  await context.route("**/*", route => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.postData()?.includes(secret)) sensitiveAttempts.push(url.pathname);
    if (url.origin !== origin.origin || (req.method() !== "GET" && url.pathname !== api + "session")) {
      unexpected.push(url.pathname);
      return route.abort("blockedbyclient");
    }
    return route.continue();
  });
  const page = await context.newPage();
  const asset = page.waitForResponse(response => /^\/assets\/LiveSpace-[\w-]+\.js$/.test(new URL(response.url()).pathname));
  const html = await page.goto(origin.origin + "/index.html?source=live#models");
  const live = await asset;
  const digest = bytes => createHash("sha256").update(bytes).digest("hex");
  const served = {};
  for (const [path, response] of [["index.html", html], [join("assets", basename(new URL(live.url()).pathname)), live]]) {
    assert.equal(response.status(), 200);
    served[path] = digest(await response.body());
    assert.equal(served[path], digest(await readFile(join(process.env.NANA_ARCHIVE_WEB_ROOT, path))));
  }

  await page.getByLabel("Subject ID", {exact: true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact: true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name: "安全连接", exact: true}).tap();
  await expect(page.getByRole("region", {name: "对话模型运行状态"})).toBeVisible();
  await expect(page.getByText("宿主配置 · revision " + before.revision, {exact: false})).toBeVisible();
  await page.getByRole("button", {name: "添加供应商草稿", exact: true}).tap();
  const form = page.getByRole("region", {name: "供应商配置草稿", exact: true});
  const preset = form.getByRole("combobox", {name: "供应商预设", exact: true});
  const provider = form.getByLabel("供应商配置 ID", {exact: true});
  const model = form.getByLabel("模型配置 ID", {exact: true});
  const address = form.getByLabel("已确认的 Base URL", {exact: true});
  const register = form.getByRole("button", {name: "注册模型配置", exact: true});
  await preset.selectOption("deepseek");
  await provider.fill(savedId);
  await model.fill("fixture.new-model");
  await expect(address).toHaveValue(savedAddress);
  await expect(register).toBeEnabled();
  for (const [next, url] of [["anthropic", "https://api.anthropic.com/v1"], ["deepseek", "https://api.deepseek.com"]]) {
    await preset.selectOption(next);
    await expect(address).toHaveValue(url);
    await expect(provider).toBeEmpty();
    await expect(model).toBeEmpty();
    await expect(register).toBeDisabled();
    await expect(form).toContainText("宿主已保存的供应商、模型及 API Key 保留");
  }
  assert.ok(!(await page.content()).includes(secret));
  assert.ok(!(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).includes(secret));
  assert.deepEqual(await settings(), before);
  assert.deepEqual(await credentials(), beforeCredentials);
  assert.deepEqual(unexpected, []);
  assert.deepEqual(sensitiveAttempts, []);
  console.log(JSON.stringify({viewport: page.viewportSize(), servedArchiveSha256: served,
    originalHttpsGateway: true, syntheticHostCredentialAvailableBeforeAndAfter: true,
    credentialInPageOrWebStorage: false, previousDraftTargetCleared: true,
    savedConfigurationUnchanged: true, browserImplicitWrites: 0}, null, 2));
} finally {
  await browser.close();
  await client.dispose();
}
