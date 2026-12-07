import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFile, readdir, stat} from "node:fs/promises";
import {createRequire} from "node:module";
import {dirname, join, resolve} from "node:path";

const [targetPath, app, viteOrigin, gatewayPid] = process.argv.slice(2);
const target = JSON.parse(await readFile(targetPath, "utf8"));
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
assert.equal(target.source_commit, "e47bab4b5c2fb0850e450ca6bfed37ce12b12f24");
const origin = new URL(target.origin);
const archiveRoot = process.env.NANA_ARCHIVE_WEB_ROOT;
const vite = archiveRoot ? undefined : new URL(viteOrigin);
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(origin.protocol, "https:");
if (vite) assert.equal(vite.hostname, "127.0.0.1");
const {chromium, expect, request} = createRequire(resolve(app, "package.json"))("@playwright/test");
const prefix = "/api/nana-space/v2/";
const reads = leaf => origin.origin + prefix + leaf;
const viewport = {width: 390, height: 844};
const assets = vite ? await request.newContext({maxRedirects: 0}) : undefined;
const browser = await chromium.launch({executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"]});
try {
  const context = await browser.newContext({ignoreHTTPSErrors: true, isMobile: true, hasTouch: true, viewport, serviceWorkers: "block"});
  await context.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin.origin) return route.abort("blockedbyclient");
    if (!vite || url.pathname.startsWith(prefix)) return route.continue();
    // Only development assets come from Vite. No BFF data is substituted.
    return assets.get(new URL(url.pathname + url.search, vite).href).then(response => route.fulfill({response}));
  });
  const page = await context.newPage();
  const writes = [];
  page.on("request", req => {
    const url = new URL(req.url());
    if (url.pathname.startsWith(prefix) && req.method() !== "GET")
      writes.push(req.method() + " " + url.pathname.slice(prefix.length));
  });

  const waitFor = leaf => page.waitForResponse(res => res.url() === reads(leaf) && res.status() === 200);
  const boundIdentity = value => [value.subject_id, value.lineage_binding];
  const memoryView = "views/memories";
  const servedArchiveAssets = {};
  let assetPath, loadedModule;
  if (archiveRoot) {
    const asset = (await readdir(join(archiveRoot, "assets"))).find(name => /^LiveSpace-.+\.js$/.test(name));
    assert.ok(asset);
    assetPath = "assets/" + asset;
    loadedModule = page.waitForResponse(res => res.url() === origin.origin + "/" + assetPath);
  }
  const index = await page.goto(origin.origin + "/index.html?source=live#memories");
  if (archiveRoot) {
    const sha = data => createHash("sha256").update(data).digest("hex");
    for (const [path, response] of [["index.html", index], [assetPath, await loadedModule]]) {
      assert.equal(response.status(), 200);
      const received = sha(await response.body());
      assert.equal(received, sha(await readFile(join(archiveRoot, path))));
      servedArchiveAssets[path] = received;
    }
  }
  await page.getByLabel("Subject ID", {exact: true}).fill(target.subject_id);
  await page.getByLabel("会话口令", {exact: true}).fill("TEST_ONLY_NOT_SECRET_web_password");
  const loaded = waitFor(memoryView);
  await page.getByRole("button", {name: "安全连接", exact: true}).tap();
  const initial = await (await loaded).json();
  assert.equal(initial.subject_id, target.subject_id);
  assert.ok(initial.data.memories.some(record => record.memory_id === target.project_id));
  await expect(page.getByText(target.project_text, {exact: true})).toBeVisible();
  await expect(page.getByText(target.public_text, {exact: true})).toBeVisible();

  const resume = () => page.evaluate(() => window.dispatchEvent(new Event("online")));
  await context.setOffline(true);
  await resume();
  await expect(page.locator(".v3-error")).toContainText("连接已断开");
  await expect(page.getByText(target.project_text, {exact: true})).toHaveCount(0);

  const fixturePhase = async (sig, marker) => {
    process.kill(Number(gatewayPid), sig);
    await expect.poll(async () => stat(join(dirname(targetPath), marker)).then(() => true, () => false)).toBe(true);
  };
  await fixturePhase("SIGUSR1", "unavailable");
  let actualTimeout = false;
  const waitForBlockedProjection = async route => {
    // Send the GET to the original HTTPS BFF, then interrupt the browser leg
    // when the real reader has not returned within the fixture's deadline.
    await assert.rejects(route.fetch({maxRedirects: 0, timeout: 1700}), /timeout/i);
    actualTimeout = true;
    return route.abort("failed");
  };
  await page.route(reads(memoryView), waitForBlockedProjection);
  const boot = waitFor("bootstrap");
  await context.setOffline(false);
  await resume();
  const reconnected = await (await boot).json();
  assert.deepEqual(boundIdentity(reconnected), boundIdentity(initial));
  assert.equal(reconnected.owner_epoch, initial.owner_epoch);
  assert.deepEqual(reconnected.privacy_scope, ["PUBLIC"]);
  const region = page.getByRole("region", {name: "记忆读取状态", exact: true});
  await expect(region.getByRole("status")).toHaveText("已核对同一主体的连接，当前记忆尚未核实。请重新读取记忆。");
  assert.ok(actualTimeout);
  await expect(page.getByText(target.project_text, {exact: true})).toHaveCount(0);
  await expect(page.getByText(target.public_text, {exact: true})).toHaveCount(0);
  await expect(page.getByText("0 条可见记忆", {exact: true})).toHaveCount(0);

  await fixturePhase("SIGUSR2", "restored");
  await page.unroute(reads(memoryView), waitForBlockedProjection);
  const readBack = waitFor(memoryView);
  await region.getByRole("button", {name: "重新读取记忆", exact: true}).tap();
  const recovered = await (await readBack).json();
  assert.deepEqual(boundIdentity(recovered), boundIdentity(initial));
  assert.deepEqual(recovered.privacy_scope, ["PUBLIC"]);
  assert.equal(recovered.coverage, "CURRENT");
  assert.deepEqual(recovered.data.memories.map(record => record.memory_id), [target.public_id]);
  await expect(region).toHaveCount(0);
  await expect(page.getByText(target.public_text, {exact: true})).toBeVisible();
  await expect(page.getByText(target.project_text, {exact: true})).toHaveCount(0);
  assert.deepEqual(writes, ["POST session"]);
  console.log(JSON.stringify({viewport, ...(archiveRoot ? {served_archive_sha256: servedArchiveAssets} : {}),
    same_subject_lineage_and_owner: true, only_public_after_reconnect: true,
    original_memory_read_timed_out: actualTimeout,
    recovered_projection: recovered.coverage, recovered_public_records: 1,
    out_of_scope_record_hidden: true, no_false_empty: true, authentication_posts: 1, recovery_writes: 0}, null, 2));
} finally {
  await browser.close();
  if (assets) await assets.dispose();
}
