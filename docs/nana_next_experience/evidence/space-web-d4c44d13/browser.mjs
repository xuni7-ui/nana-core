import assert from "node:assert/strict";
import {createHash, randomUUID} from "node:crypto";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {basename, join, resolve} from "node:path";

const {chromium, request, expect} = createRequire(resolve(process.env.NANA_SPACE_APP, "package.json"))("@playwright/test");
const target = JSON.parse(await readFile(process.env.NANA_V2_TARGET, "utf8"));
const origin = new URL(target.origin);
const webRoot = process.env.NANA_ARCHIVE_WEB_ROOT;
const sha256 = bytes => createHash("sha256").update(bytes).digest("hex");
const url = path => origin.origin + "/api/nana-space/v2/" + path;
assert.equal(origin.hostname, "127.0.0.1");
assert.equal(origin.protocol, "https:");
assert.equal(target.realm, "OWNED_DEVELOPMENT_ONLY");
const clients = await Promise.all([1,2].map(() => request.newContext({ignoreHTTPSErrors: true,maxRedirects: 0})));
const browser = await chromium.launch({executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--disable-dev-shm-usage"]});

async function enroll(client, name) {
  const login = await client.post(url("device/login"), {data: {
    password: "TEST_ONLY_NOT_SECRET_web_password", device_name: name,
  }});
  assert.equal(login.status(), 200);
  const device = await login.json();
  const session = await client.post(url("session/native"), {data: {
    device_id: device.device_id, refresh_token: device.refresh_token, subject_id: target.subject_id,
  }});
  assert.equal(session.status(), 200);
  return {Authorization: "Bearer " + (await session.json()).access_token};
}
const parse = async (response, ...allowed) => {
  const result = await response.json();
  assert.ok(allowed.includes(response.status()), String(response.status())+" "+String(result.code ?? ""));
  return result;
};
const defaultId = settings => settings.routes.find(route=>route.operation==="COGNITION").primary_model_profile_id;
try {
  const [primary, other] = clients;
  const headers = await enroll(primary, "隔离向导 A");
  const otherHeaders = await enroll(other, "隔离客户端 B");
  const ctx = await browser.newContext({ignoreHTTPSErrors:true,isMobile:true,hasTouch:true,
    viewport:{width:390,height:844},serviceWorkers:"block"});
  await ctx.route("**/*", async route => {
    const uri = new URL(route.request().url());
    if (uri.origin !== origin.origin) return route.abort("blockedbyclient");
    return route.continue();
  });
  await ctx.addInitScript(subject => {
    window.androidBridge = {};
    window.Capacitor = {PluginHeaders: [{name:"NanaHost",
      methods:["status","launchRoute","call","bindProviderCredential"].map(name=>({name,rtype:"promise"}))}],
      async nativePromise(_plugin, method, options) {
        if(method==="status") return {paired:true,subject_id:subject};
        if(method==="launchRoute") return {page:"models"};
        const response = await fetch("/synthetic-native-bridge", {method:"POST",
          headers:{"Content-Type":"application/json"},body:JSON.stringify({method,options})});
        const data = await response.json();
        if(!response.ok) throw new Error(data.code);
        return data;
      },
    };
  }, target.subject_id);

  const read = async (client, auth, path) => parse(await client.get(url(path), {headers:auth}), 200);
  const previous = (await read(primary,headers,"views/settings")).data.provider_settings;
  const beforeDefault = defaultId(previous);
  const beforeModel = previous.models.find(model=>model.model_profile_id===beforeDefault);
  let race, readReceipts=0, routePosts=0, preflights=0;
  const writes=[];
  async function changeFromOtherClient() {
    const bootstrap = await read(other,otherHeaders,"bootstrap");
    const current = (await read(other,otherHeaders,"views/settings")).data.provider_settings;
    const id = randomUUID();
    const {revision, ...model} = beforeModel;
    const response = await other.post(url("providers/commands"), {headers:otherHeaders,data:{
      client_request_id:id,idempotency_key:id,run_generation:bootstrap.run_generation,
      owner_epoch:bootstrap.owner_epoch,expected_revision:bootstrap.revision,
      command:{operation:"UPSERT_MODEL",expected_revision:current.revision,
        model:{...model,model_profile_id:"fixture.concurrent",remote_model_id:"fixture-other-client"}},
    }});
    const result = (await parse(response,200)).data;
    assert.equal(result.state,"VERIFIED");
    return result;
  }
  await ctx.route("**/synthetic-native-bridge", async route => {
    const {method,options} = route.request().postDataJSON();
    const op=options?.operation, input=options?.data;
    let response;
    if(method==="bindProviderCredential") {
      const body = {...input, credential:"TEST_ONLY_NOT_SECRET_CONFIRMATION"};
      response=await primary.post(url("providers/credential"),{headers,data:body});
    } else if(op==="providers.command"){
      writes.push(input.command.operation);
      if(input.command.operation==="SET_CAPABILITY_ROUTE") {
        routePosts++;
        assert.equal(routePosts,1);
        const concurrent = await changeFromOtherClient();
        response=await primary.post(url("providers/commands"), {headers,data:input});
        const result=await parse(response,409);
        race={status:response.status(),code:result.code,requestId:input.client_request_id,
          previousRevision:input.command.expected_revision,acceptedRevision:concurrent.result.configuration_revision};
      } else {
        response=await primary.post(url("providers/commands"), {headers,data:input});
      }
    } else {
      const path=op==="bootstrap"?"bootstrap":op==="view"?"views/"+input.page:
        op==="providers.credentials"?"providers/credentials":
        op==="providers.models"?"providers/models?"+new URLSearchParams(input):
        op==="providers.candidate-readiness"?"providers/candidate-readiness?"+new URLSearchParams(input):
        op==="receipt"?"receipts/"+input.receipt_id:undefined;
      assert.ok(path,"Unexpected native operation: "+op);
      if(op==="receipt") readReceipts++;
      response=await primary.get(url(path), {headers});
      if(op==="providers.candidate-readiness"){
        const data=(await parse(response,200)).data;
        assert.equal(data.state,"READY_LOCAL_GATES");
        assert.equal(data.dispatch_happened,false);
        assert.equal(data.network_calls,0);
        preflights++;
      }
    }
    return route.fulfill({response});
  });
  const page = await ctx.newPage();
  const wizard = page.getByRole("region",{name:"模型配置向导",exact:true});
  const status=wizard.getByRole("status");
  const liveAsset = page.waitForResponse(response => {
    const uri = new URL(response.url());
    return uri.origin === origin.origin && /^\/assets\/LiveSpace-[A-Za-z0-9_-]+\.js$/.test(uri.pathname);
  });
  const html = await page.goto(origin.origin + "/index.html?source=live#models");
  const live = await liveAsset;
  const liveName = join("assets", basename(new URL(live.url()).pathname));
  assert.equal(html.status(), 200);
  assert.equal(live.status(), 200);
  const served = {"index.html": sha256(await html.body()), [liveName]: sha256(await live.body())};
  for (const [path, digest] of Object.entries(served))
    assert.equal(digest, sha256(await readFile(join(webRoot,path))), path);
  await wizard.getByRole("combobox",{name:"服务商",exact:true}).selectOption("compatible");
  await wizard.getByLabel("API 地址",{exact:true}).fill("https://catalog.example/v1");
  await wizard.getByRole("button",{name:"继续，绑定 API Key",exact:true}).tap();
  await wizard.getByRole("combobox",{name:"服务商模型目录",exact:true}).selectOption("fixture-activation-candidate");
  await wizard.getByRole("button",{name:"保存候选并预检",exact:true}).tap();
  await expect(status).toContainText("本地授权与预算已核对");
  await wizard.getByRole("button",{name:"设为默认对话模型",exact:true}).tap();
  await expect.poll(()=>race?.code).toBe("REVISION_CONFLICT");
  const settings=(await read(primary,headers,"views/settings")).data.provider_settings;
  assert.equal(defaultId(settings),beforeDefault);
  assert.equal(settings.revision,race.acceptedRevision);
  assert.equal(race.acceptedRevision,race.previousRevision+1);
  assert.ok(settings.models.some(model=>model.remote_model_id==="fixture-other-client"));
  assert.equal((await primary.get(url("receipts/"+race.requestId),{headers})).status(),404);
  await expect(status).toContainText("本次未切换默认模型");
  await expect(wizard.getByRole("button",{name:"重新预检候选",exact:true})).toBeEnabled();
  await expect(page.getByRole("region",{name:"对话模型运行状态"})).toContainText("已保存的默认模型："+beforeModel.remote_model_id);
  await expect(page.getByRole("region",{name:"待核验宿主操作"})).toHaveCount(0);
  await expect(wizard.getByRole("button",{name:"设为默认对话模型",exact:true})).toHaveCount(0);
  assert.deepEqual(writes,["UPSERT_PROVIDER","UPSERT_MODEL","SET_CAPABILITY_ROUTE"]);
  assert.equal(readReceipts,0);
  assert.ok(settings.models.some(row=>row.remote_model_id==="fixture-activation-candidate"));
  console.log(JSON.stringify({viewport:page.viewportSize(), servedArchiveSha256:served,
    gatewayStatus:race.status,gatewayCode:race.code,matchingReceiptAbsent:true,preflights,routePosts,
    defaultStill:beforeModel.remote_model_id,concurrentWriteRetained:true,noRetry:true,
    noUnknownReceipt:true,validCandidateStillSaved:true}));
} finally {
  await browser.close();
  await Promise.all(clients.map(client=>client.dispose()));
}
