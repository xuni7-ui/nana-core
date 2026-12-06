import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { connect } from "node:net";
import { createServer } from "node:tls";
import { pathToFileURL } from "node:url";

const [scenario, configPath, label] = process.argv.slice(2);
const fixture = JSON.parse(readFileSync(configPath, "utf8"));
const loopback = "127.0.0.1";
const panel = `https://${loopback}:${fixture.panelPort}`;
if (scenario === "relay") {
  const server = createServer({ key: readFileSync(fixture.serverKey), cert: readFileSync(fixture.serverCert) },
    (client) => {
      const backend = connect(fixture.gatewayPort, loopback);
      client.on("error", () => backend.destroy());
      backend.on("error", () => client.destroy());
      client.on("close", () => backend.destroy());
      backend.on("close", () => client.destroy());
      client.pipe(backend).pipe(client);
    });
  server.listen(fixture.spacePort, loopback);
} else {
  const { chromium } = await import(pathToFileURL(fixture.playwright).href);
  const browser = await chromium.launch({ executablePath: fixture.chromium, args: [
    `--ignore-certificate-errors-spki-list=${fixture.spki}`, "--no-proxy-server",
  ] });
  try {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
      clientCertificates: [{ origin: panel, certPath: fixture.operatorCert, keyPath: fixture.operatorKey }],
    });
    const page = await context.newPage();
    page.setDefaultTimeout(25000);
    if (scenario === "chat") {
      await page.goto(`https://${loopback}:${fixture.spacePort}/index.html?source=live#chat`);
      await page.getByLabel("Subject ID", { exact: true }).fill(fixture.subject);
      await page.getByLabel("会话口令", { exact: true }).fill(fixture.password);
      const session = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith("/session")
        && r.request().method() === "POST");
      await page.getByRole("button", { name: "安全连接", exact: true }).click();
      assert.equal((await session).status(), 200);
      const text = "先不聊这个话题";
      await page.getByLabel("输入消息", { exact: true }).fill(text);
      // Read the original gateway's event or JSON receipt after the UI submits exactly once.
      let posts = 0;
      page.on("request", (request) => {
        if (request.method() === "POST" && /\/messages(?:\/stream)?$/.test(new URL(request.url()).pathname)) posts++;
      });
      const replied = page.waitForResponse((r) => r.request().method() === "POST"
        && /\/messages(?:\/stream)?$/.test(new URL(r.url()).pathname));
      await page.getByRole("button", { name: "发送", exact: true }).click();
      const response = await replied;
      assert.equal(response.status(), 200);
      const textReply = "这个话题先停在这里。";
      await page.getByText(textReply, { exact: true }).last().waitFor({ state: "visible" });
      const key = response.request().postDataJSON().client_request_id;
      assert.match(key, /^[\w.:-]+$/);
      const receipt = await page.evaluate(async (requestId) => {
        const saved = await fetch("/api/nana-space/v2/receipts/" + encodeURIComponent(requestId));
        if (!saved.ok) throw new Error("ORIGINAL_CHAT_RECEIPT_UNAVAILABLE");
        return saved.json();
      }, key);
      assert.equal(receipt.subject_id, fixture.subject);
      assert.equal(receipt.data.receipt_id, key);
      assert.equal(receipt.data.state, "VERIFIED");
      assert.equal(receipt.data.result.text, textReply);
      assert.equal(receipt.data.result.external_delivery, false);
      assert.equal(posts, 1);
      console.log(JSON.stringify({ authenticLogin: true, renderedReply: true, exactlyOneMessage: true,
        readOriginalReceipt: true,
        transport: new URL(response.url()).pathname.split("/").at(-1) }));
    } else {
      await page.goto(panel);
      await page.getByRole("heading", { name: "Nana 独立维护" }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      if (scenario === "start") {
        await page.getByRole("button", { name: "提交一次网关恢复" }).tap();
      } else if (scenario === "stale-start") {
        await page.locator('form[action="/recover"]').evaluate((form) => form.submit());
      } else if (scenario === "verify") {
        await page.getByRole("button", { name: "查询原恢复回执" }).tap();
      } else if (scenario === "history") {
        await page.getByText("最近事故记录").tap();
        assert.match(await page.locator("details pre").innerText(), /OBSERVATION_CHANGED/);
        assert.match(await page.locator("details pre").innerText(), /GATEWAY_START_VERIFIED/);
      } else {
        throw new Error("UNKNOWN_BROWSER_SCENARIO");
      }
      if (label) await page.getByText(label, { exact: true }).first().waitFor({ state: "visible" });
      const receipt = await page.locator("#recovery-receipt").innerText();
      assert.ok(!(await page.locator("body").innerText()).includes(fixture.subject));
      console.log(JSON.stringify({ width: 390, receipt }));
    }
  } finally {
    await browser.close();
  }
}
