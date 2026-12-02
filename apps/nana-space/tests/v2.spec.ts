import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
const targetPath = process.env.NANA_V2_TARGET!;
test("v2 actual same Core ten pages, scoped dialogue, cookies, revoke and host lifecycle", async ({
  page,
}, info) => {
  const target = JSON.parse(await readFile(targetPath, "utf8"));
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/index.html?source=live#home");
  await page.getByLabel("Subject ID", { exact: true }).fill(target.subject_id);
  await page
    .getByLabel("会话口令", { exact: true })
    .fill("TEST_ONLY_NOT_SECRET_web_password");
  await page.getByRole("button", { name: "安全连接", exact: true }).click();
  const subjectView = page.locator("main");
  await expect(subjectView).toHaveAttribute("data-subject-id", target.subject_id);
  const cookies = await page.context().cookies();
  expect(cookies.find((c) => c.name === "__Host-nana_v2")).toMatchObject({
    httpOnly: true,
    secure: true,
    sameSite: "Strict",
  });
  for (const route of [
    "home",
    "memories",
    "goals",
    "journal",
    "world",
    "growth",
    "devices",
    "runtime",
    "settings",
    "chat",
  ]) {
    await page.goto("/index.html?source=live#" + route, { waitUntil: "domcontentloaded" });
    await expect(subjectView).toHaveAttribute("data-subject-id", target.subject_id);
    await expect(page.locator("main h1").first()).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    ).toBe(true);
    await expect(page.locator("main")).not.toContainText(
      "把下一场流星雨留给我们",
    );
  }
  await page.getByLabel("输入消息").fill("先不聊这个话题");
  const sent = page.waitForRequest((request) =>
    /\/messages(?:\/stream)?$/.test(request.url()) && request.method() === "POST",
  );
  await page.getByRole("button", { name: "发送", exact: true }).click();
  const key = (await sent).postDataJSON().idempotency_key;
  await expect.poll(async () => {
    const response = await page.request.get(`/api/nana-space/v2/receipts/${encodeURIComponent(key)}`);
    if (!response.ok()) return undefined;
    return (await response.json()).data;
  }).toMatchObject({ state: "VERIFIED", result: { mode: "RESPECT_BOUNDARY" } });
  await expect(page.getByRole("log")).toContainText("这个话题先停在这里");
  expect(
    await page.evaluate(() =>
      Object.entries(localStorage).some(([k, v]) =>
        /token|password|secret|refresh/i.test(k + v),
      ),
    ),
  ).toBe(false);
  await page.screenshot({
    path: info.outputPath("chat.png"),
    fullPage: true,
  });
  await page.reload();
  await expect(subjectView).toHaveAttribute("data-subject-id", target.subject_id);
  await expect(page.locator(".live-turn")).toHaveCount(0); // no private browser cache/replay
  await page.getByRole("button", { name: "退出并清除本机视图" }).click();
  await expect(page.getByLabel("Subject ID", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Subject ID", { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});
