import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFile, writeFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {basename, dirname, join} from "node:path";

const [targetPath, webRoot, webProject] = process.argv.slice(2);
const require = createRequire(join(webProject, "package.json"));
const {chromium, expect} = require("@playwright/test");
const target = JSON.parse(await readFile(targetPath, "utf8"));
const origin = new URL(target.origin);
assert.equal(origin.protocol, "https:");
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
assert.equal(target.synthetic_sequence_qualification, true);

const api = "/api/nana-space/v2/";
const prefix = "SYNTHETIC: 我想输入";
const sends = [];
const receiptReads = [];
let original, recovered;
const browser = await chromium.launch({executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"]});
try {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, serviceWorkers: "block", isMobile: true, hasTouch: true,
    viewport: {width: 390, height: 480},
  });
  await context.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin.origin) return route.abort("blockedbyclient");
    if (request.method() === "POST" && url.pathname === api + "messages") {
      const {client_request_id: id, text} = request.postDataJSON();
      assert.equal(text, prefix + "拼音");
      sends.push(id);
      await writeFile(target.synthetic_release_marker, "");
      const response = await route.fetch({maxRedirects: 0, maxRetries: 0});
      assert.equal(response.status(), 200);
      original = await response.json();
      assert.equal(original.data.receipt_id, id);
      assert.equal(original.data.state, "VERIFIED");
      assert.equal(original.data.dispatch_happened, true);
      assert.match(original.data.result.text, /SYNTHETIC individual original response/);
      await writeFile(join(dirname(targetPath), "evict-receipt.fixture"), id);
      return route.abort("connectionreset");
    }
    if (request.method() === "GET" && url.pathname.startsWith(api + "receipts/")) {
      receiptReads.push(basename(url.pathname));
      const response = await route.fetch({maxRedirects: 0, maxRetries: 0});
      assert.equal(response.status(), 200);
      recovered = await response.json();
      return route.fulfill({response});
    }
    return route.continue();
  });

  const page = await context.newPage();
  const bundle = page.waitForResponse(response => /\/assets\/LiveSpace-[^/]+\.js$/.test(new URL(response.url()).pathname));
  const entry = await page.goto(origin.origin + "/index.html?source=live#chat");
  const digest = bytes => createHash("sha256").update(bytes).digest("hex");
  async function compareFile(response, file) {
    assert.equal(response.status(), 200);
    const actual = digest(await response.body());
    assert.equal(actual, digest(await readFile(join(webRoot, file))));
    return actual;
  }
  const entrySha256 = await compareFile(entry, "index.html");
  await page.getByLabel("Subject ID", {exact: true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact: true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", {name: "安全连接", exact: true}).tap();
  const live = await bundle;
  const bundleFile = "assets/" + basename(new URL(live.url()).pathname);
  const bundleSha256 = await compareFile(live, bundleFile);

  await page.getByRole("button", {name: "逐字回复 · 开", exact: true}).tap();
  const composer = page.getByRole("textbox", {name: "输入消息", exact: true});
  await composer.fill(prefix + "pin");
  await composer.evaluate(input => {
    input.dispatchEvent(new CompositionEvent("compositionstart", {bubbles: true}));
    input.dispatchEvent(new CompositionEvent("compositionend", {bubbles: true, data: "拼音"}));
    const confirm = new KeyboardEvent("keydown", {
      key: "Enter", ctrlKey: true, keyCode: 229, bubbles: true, cancelable: true,
    });
    assertFixture();
    input.dispatchEvent(confirm);
    function assertFixture() {
      if (confirm.keyCode !== 229 || confirm.isComposing) throw new Error("Invalid IME fixture");
    }
  });
  await expect(composer).toHaveValue(prefix + "pin");
  await expect(composer).toBeFocused();
  assert.deepEqual(sends, []);
  await composer.evaluate((input, start) => input.setSelectionRange(start, input.value.length), prefix.length);
  await page.keyboard.insertText("拼音");
  await expect(composer).toHaveValue(prefix + "拼音");

  await page.getByRole("button", {name: "发送", exact: true}).tap();
  const turn = page.locator(".live-turn");
  await expect(turn).toContainText("等待核验");
  const newDraft = "SYNTHETIC unsent follow-up";
  await composer.fill(newDraft);
  const verify = turn.getByRole("button", {name: "核验这条回执", exact: true});
  await verify.tap();
  await expect(turn).toContainText("原回执已核验，当前没有可恢复的回复。");
  await expect(turn).toContainText("已核验 · 无正文");
  await expect(turn).toHaveCount(1);
  await expect(verify).toHaveCount(0);
  await expect(composer).toHaveValue(newDraft);
  assert.equal(sends.length, 1);
  assert.deepEqual(receiptReads, sends);
  assert.deepEqual(recovered.data, {...original.data, result: {}});
  for (const field of ["subject_id", "lineage_binding", "owner_epoch", "run_generation", "session_generation"])
    assert.equal(recovered[field], original[field]);

  console.log(JSON.stringify({
    viewport: page.viewportSize(), entrySha256, bundleFile, bundleSha256,
    imeCommitPosts: 0, originalMessagePosts: sends.length, originalResponseDropped: true,
    sameReceiptReads: receiptReads.length, receiptState: recovered.data.state,
    receivedWithoutBody: true, newDraftPreserved: true,
  }, null, 2));
} finally {
  await browser.close();
}
