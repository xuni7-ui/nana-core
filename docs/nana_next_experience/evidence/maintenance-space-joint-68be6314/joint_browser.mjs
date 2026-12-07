import assert from "node:assert/strict";
import {readFile,writeFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {resolve} from "node:path";
const cfg=JSON.parse(await readFile(process.argv[2],"utf8"));
assert.ok([cfg.panelOrigin,cfg.spaceOrigin].every(o=>new URL(o).hostname==="127.0.0.1"));
const require=createRequire(resolve(cfg.playwright,"package.json"));
const {chromium}=require(cfg.playwright);
const browser=await chromium.launch({executablePath:"/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking"]});
try {
  const ctx=await browser.newContext({ignoreHTTPSErrors:true,isMobile:true,hasTouch:true,
    clientCertificates:[{origin:cfg.panelOrigin,certPath:cfg.operatorCert,keyPath:cfg.operatorKey}],
    viewport:{width:390,height:844},serviceWorkers:"block"});
  ctx.setDefaultTimeout(7500);
  ctx.setDefaultNavigationTimeout(9000);
  const writes=[];
  await ctx.route("**/*",async route=>{
    const request=route.request(), url=new URL(request.url());
    if(![cfg.panelOrigin,cfg.spaceOrigin].includes(url.origin))return route.abort("blockedbyclient");
    if(request.method()!=="GET"){
      writes.push(url.pathname);
      if(!["/verify-recovery","/api/nana-space/v2/session","/api/nana-space/v2/messages", "/api/nana-space/v2/messages/stream"].includes(url.pathname))
        return route.abort("blockedbyclient");
    }
    return route.continue();
  });
  const panel=await ctx.newPage();
  console.error("loading independent panel");
  let http=await panel.goto(cfg.panelOrigin);
  assert.equal(http.status(),200);
  await panel.getByRole("heading",{name:"Nana 独立维护"}).waitFor();
  const receipt=panel.locator("#recovery-receipt");
  const start=panel.getByRole("button",{name:"提交一次网关恢复"});
  assert.equal(await receipt.innerText(),cfg.attempt);
  assert.equal(await start.isEnabled(),false);
  console.error("verifying original attempt");
  await panel.getByRole("button",{name:"查询原恢复回执"}).tap();
  await panel.getByText("原网关监听已核实，聊天仍需独立确认",{exact:true}).first().waitFor();
  assert.equal(await receipt.innerText(),cfg.attempt);
  assert.equal(await start.isEnabled(),false);
  assert.ok(!(await panel.locator("#current-chat").innerText()).includes("可在原 Nana Space 试发一条消息"));
  assert.ok(!(await panel.locator("body").innerText()).includes(cfg.subject));
  console.error("loading Space");
  const space=await ctx.newPage();
  http=await space.goto(cfg.spaceOrigin+"/index.html?source=live#chat");
  assert.equal(http.status(),200);
  await space.getByLabel("Subject ID",{exact:true}).fill(cfg.subject);
  await space.getByLabel("会话口令",{exact:true}).fill(cfg.password);
  console.error("submitting DEV login");
  await space.getByRole("button",{name:"安全连接",exact:true}).tap();
  await space.getByText("已登录 · 主体已停机",{exact:true}).waitFor();
  const send=space.getByRole("button",{name:"发送",exact:true});
  const editor=space.getByRole("textbox",{name:"输入消息",exact:true});
  const draft="不要处理这个话题";
  await editor.fill(draft);
  assert.equal(await send.isEnabled(),false);
  await editor.press("Control+Enter");
  assert.deepEqual(writes,["/verify-recovery","/api/nana-space/v2/session"]);
  console.error("waiting for owner; no message POST while stopped");
  await writeFile(cfg.readyMarker,"");
  await space.waitForFunction(()=>document.querySelector(".v3-composer .v3-send:enabled"),
    null,{timeout:18000});
  assert.equal(await send.isEnabled(),true);
  assert.equal(await editor.inputValue(),draft);
  assert.deepEqual(writes,["/verify-recovery","/api/nana-space/v2/session"]);
  const original=space.waitForResponse(response=>/\/api\/nana-space\/v2\/messages(?:\/stream)?$/.test(new URL(response.url()).pathname));
  await send.tap();
  const sent=await original;
  assert.equal(sent.status(),200);
  const id=sent.request().postDataJSON().client_request_id;
  await space.getByRole("log",{name:"当前会话",exact:true}).getByText("这个话题先停在这里。",{exact:true}).first().waitFor();
  const result=await space.evaluate(async requestId=>{
    const response=await fetch("/api/nana-space/v2/receipts/"+encodeURIComponent(requestId));
    return response.json();
  },id);
  assert.equal(result.subject_id,cfg.subject);
  assert.equal(result.lineage_binding,cfg.lineage);
  assert.equal(result.data.receipt_id,id);
  assert.equal(result.data.state,"VERIFIED");
  assert.equal(result.data.result.external_delivery,false);
  assert.equal(result.data.result.text,"这个话题先停在这里。");
  const messages=writes.filter(route=>route.startsWith("/api/nana-space/v2/messages")).length;
  assert.equal(messages,1);
  assert.equal(writes.length,3);
  console.log(JSON.stringify({viewport:{width:390,height:844},maintenanceMtlsHttp:200,
    verifyPosts:1,gatewayStartPosts:0,webLoginPosts:1,messagePostsBeforeOwner:0,
    draftRetainedWithoutReplay:true,messagePosts:messages,verifiedReplyReceipt:true,
    externalDelivery:false,actualAndroid:false}));
} finally {await browser.close();}
