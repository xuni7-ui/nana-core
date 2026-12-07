import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile, readdir } from "node:fs/promises";
import { createRequire } from "node:module";
import { basename, join, resolve } from "node:path";

const [targetPath, webRoot, webProject] = process.argv.slice(2);
const target = JSON.parse(await readFile(targetPath, "utf8"));
const origin = new URL(target.origin);
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(origin.protocol, "https:");
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
const { chromium, expect } = createRequire(resolve(webProject, "package.json"))("@playwright/test");
const digest = body => createHash("sha256").update(body).digest("hex");
const asset = "/assets/" + (await readdir(join(webRoot, "assets"))).find(name => /^LiveSpace-.+\.js$/.test(name));
const prefix = "/api/nana-space/v2";
const browser = await chromium.launch({executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"]});
try {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, isMobile: true, hasTouch: true,
    viewport: {width: 390, height: 844}, serviceWorkers: "block",
  });
  const page = await context.newPage();
  const responses = new Map();
  page.on("response", response => responses.set(new URL(response.url()).pathname, response));
  const posts = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST" && path.startsWith(prefix)) posts.push(path.slice(prefix.length));
  });
  const index = await page.goto(origin.href + "index.html?source=live#growth");
  const indexDigest = digest(await index.body());
  assert.equal(indexDigest, digest(await readFile(join(webRoot, "index.html"))));
  await page.getByLabel("Subject ID", {exact:true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact:true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  const growthResponse = page.waitForResponse(response => response.url() === origin.origin + prefix + "/views/growth");
  await page.getByRole("button", {name:"安全连接", exact:true}).tap();
  const growth = await growthResponse;
  assert.equal(growth.status(), 200);
  const growthProjection = await growth.json();
  assert.equal(growthProjection.subject_id, target.subject_id);
  const method = growthProjection.data.items.find(row => row.reference === target.lesson_id);
  assert.equal(growthProjection.coverage, "CURRENT");
  assert.equal(method?.state, "CANDIDATE");
  const methods = page.locator("section.v3-card").filter({has: page.getByRole("heading", {name:"近期学习方法", exact:true})});
  await expect(methods).toContainText("候选 · 待验证");
  await methods.getByText("查看来源").tap();
  await expect(methods.getByText(target.lesson_id, {exact:true})).toBeVisible();
  const liveAsset = responses.get(asset);
  assert.equal(liveAsset?.status(), 200);
  const liveDigest = digest(await liveAsset.body());
  assert.equal(liveDigest, digest(await readFile(join(webRoot, "assets", basename(asset)))));

  const memoriesResponse = page.waitForResponse(response => response.url() === origin.origin + prefix + "/views/memories");
  await page.evaluate(() => { location.hash = "memories"; });
  const initial = await (await memoriesResponse).json();
  assert.equal(initial.data.memories.length, 32);
  assert.ok(initial.data.memories.every(row => row.memory_id !== target.original_note_id));
  const keyword = "OBSERVATION-TEST";
  await page.getByLabel("搜索记忆", {exact:true}).fill(keyword);
  const searchResponse = page.waitForResponse(response => response.url() === origin.origin + prefix + "/memories/search");
  await page.getByRole("button", {name:"查找更早记忆", exact:true}).tap();
  const search = await searchResponse;
  assert.equal(search.status(), 200);
  const [old] = (await search.json()).data.memories;
  assert.equal(old.memory_id, target.original_note_id);
  const cards = page.locator(".v3-memory-card");
  await cards.filter({hasText: old.text}).tap();
  const detail = page.getByRole("region", {name:"记忆详情", exact:true});
  await expect(detail).toContainText(old.source_evidence_id);
  const newText = "SYNTHETIC corrected to Friday";
  await page.getByRole("button", {name:"更新这条备注", exact:true}).tap();
  await page.getByLabel("记忆草稿内容").fill(newText);
  await page.getByLabel("同意将这条用户备注保存到云端记忆").check();
  const noteResponse = page.waitForResponse(response => response.url() === origin.origin + prefix + "/memories/notes");
  const refreshedResponse = page.waitForResponse(response => response.url() === origin.origin + prefix + "/views/memories");
  await page.getByRole("button", {name:"保存备注", exact:true}).tap();
  const note = await noteResponse;
  assert.equal(note.status(), 200);
  const receipt = await note.json();
  assert.equal(receipt.data.state, "VERIFIED");
  assert.equal(receipt.data.result.correction_of, old.memory_id);
  const refreshed = await (await refreshedResponse).json();
  assert.equal(refreshed.subject_id, initial.subject_id);
  assert.ok(refreshed.data.memories.every(row => row.memory_id !== old.memory_id));
  const current = refreshed.data.memories.find(row => row.memory_id === receipt.data.result.memory_id);
  assert.equal(current?.assessment, "CURRENT");
  assert.notEqual(current.source_evidence_id, old.source_evidence_id);
  await expect(cards.filter({hasText: old.text})).toHaveCount(0);
  await expect(cards.filter({hasText:newText})).toContainText("当前备注");
  await cards.filter({hasText:newText}).tap();
  await expect(detail).toContainText(current.source_evidence_id);
  await expect(detail).not.toContainText(old.source_evidence_id);
  assert.deepEqual(posts, ["/session", "/memories/search", "/memories/notes"]);

  console.log(JSON.stringify({
    core_source: target.source_commit, viewport: page.viewportSize(),
    served_index_sha256: indexDigest, served_live_module_sha256: liveDigest,
    learning_projection_http: growth.status(), learning_candidate_source_matches: true,
    recent_memory_window: initial.data.memories.length, archived_search_http: search.status(),
    note_receipt_http: note.status(), note_receipt_state: receipt.data.state,
    current_source_matches: true, previous_note_absent: true,
    note_submissions: posts.filter(path => path === "/memories/notes").length,
    same_subject: refreshed.subject_id === initial.subject_id,
    paid_or_external_model_calls: 0,
  }, null, 2));
} finally {
  await browser.close();
}
