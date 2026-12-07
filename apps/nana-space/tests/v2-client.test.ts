import { test, expect, vi, afterEach } from "vitest";
import { V2Client, envelope, V2Error, noteFailureState } from "../src/data/v2";
const sample = () => ({
  contract: "nana-space-live/v2",
  realm: "OWNED_DEVELOPMENT_ONLY",
  execution_authority: false,
  subject_id: "test-subject",
  lineage_binding: "a".repeat(64),
  owner_epoch: 1,
  as_of_us: 1,
  revision: 0,
  session_generation: 1,
  run_generation: "b".repeat(32),
  coverage: "NO_DATA",
  privacy_scope: ["PUBLIC", "PROJECT"],
  source_refs: [],
  capabilities: {},
  data: {},
});
afterEach(() => vi.unstubAllGlobals());
test("a dropped HTTP body keeps reads retryable and writes uncertain", async () => {
  const brokenBody = () => new Response(new ReadableStream({
    start(controller) { controller.error(new TypeError("SYNTHETIC connection reset after headers")); },
  }));
  const request = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(sample())))
    .mockImplementation(brokenBody);
  vi.stubGlobal("fetch", request);
  const client = new V2Client();
  await client.bootstrap();
  await expect(client.receipt("message-1")).rejects.toMatchObject({code:"CONNECTION_LOST"});
  await expect(client.write("message", {idempotency_key:"message-2",run_generation:sample().run_generation}))
    .rejects.toMatchObject({code:"UNKNOWN_VERIFY_ONLY"});
  expect(request.mock.calls.map(([, options]) => options.method)).toEqual(["GET", "GET", "POST"]);
});
test('finite sequence writes preserve child IDs, cover independent phase ceilings, and do not retry UNKNOWN',async()=>{
  const timeouts:number[]=[];
  vi.stubGlobal('AbortSignal',{timeout:(ms:number)=>{timeouts.push(ms);return new AbortController().signal;}});
  const request=vi.fn(async(_url:unknown,options?:RequestInit)=>{
    if(options?.method==='POST')throw new TypeError('SYNTHETIC lost ACK');
    return new Response(JSON.stringify(sample()),{status:200});
  });
  vi.stubGlobal('fetch',request);const client=new V2Client();await client.bootstrap();
  const body={client_request_id:'parent',idempotency_key:'parent',expected_revision:0,
    run_generation:'b'.repeat(32),owner_epoch:1,messages:[{client_message_id:'first',text:'SYNTHETIC one'},
      {client_message_id:'parent',text:'SYNTHETIC two'}]};
  await expect(client.write('message.sequence',body)).rejects.toMatchObject({code:'UNKNOWN_VERIFY_ONLY'});
  const posted=request.mock.calls.filter(c=>c[1]?.method==='POST');expect(posted).toHaveLength(1);
  expect(String(posted[0][0])).toBe('/api/nana-space/v2/messages/sequence');
  expect(JSON.parse(String(posted[0][1]?.body))).toEqual(body);
  expect(timeouts.at(-1)).toBe(2*4*600000+30000);
});
test("note rejections before admission do not become unresolved writes",()=>{
  for(const code of ["REVISION_CONFLICT","SCOPE_DENIED","INVALID_REQUEST","NATIVE_OPERATION_DENIED"])
    expect(noteFailureState(new V2Error(code),true)).toBe("REJECTED");
  expect(noteFailureState(new Error("bootstrap unavailable"),false)).toBe("REJECTED");
});
test("note transport/server uncertainty never authorizes a retry",()=>{
  for(const error of [new Error("network lost"),new V2Error("UNKNOWN_VERIFY_ONLY"),new V2Error("SERVER_ERROR")])
    expect(noteFailureState(error,true)).toBe("UNKNOWN");
});
test("late Web response after local logout is discarded before rebinding identity", async () => {
  let complete!: (x: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          complete = resolve;
        }),
    ),
  );
  const client = new V2Client();
  const pending = client.bootstrap();
  client.clear();
  complete(new Response(JSON.stringify(sample()), { status: 200 }));
  await expect(pending).rejects.toMatchObject({ code: "SESSION_REVOKED" });
});
test("authority injection, invalid scope and foreign subject fail envelope checks", () => {
  expect(envelope(sample()).subject_id).toBe("test-subject");
  expect(() => envelope({ ...sample(), execution_authority: true })).toThrow(
    V2Error,
  );
  expect(() => envelope({ ...sample(), privacy_scope: ["SECRET"] })).toThrow(
    "SCOPE_DENIED",
  );
  expect(() => envelope(sample(), "other")).toThrow("INVALID_IDENTITY");
});

test("new finite provider and backup routes use original session and unknown writes never retry", async () => {
  const request = vi.fn(async (_url: unknown, options?: RequestInit) => {
    if (options?.method === "POST")
      throw new TypeError("synthetic connection reset");
    return new Response(JSON.stringify(sample()), { status: 200 });
  });
  vi.stubGlobal("fetch", request);
  const client = new V2Client();
  await client.bootstrap();
  await client.backupStatus();
  expect(String(request.mock.calls.at(-1)?.[0])).toBe(
    "/api/nana-space/v2/backup/status",
  );
  await client.providerModels("catalog.main", 7);
  expect(String(request.mock.calls.at(-1)?.[0])).toBe(
    "/api/nana-space/v2/providers/models?provider_profile_id=catalog.main&profile_revision=7",
  );
  request.mockImplementationOnce(async () => new Response(JSON.stringify({...sample(),data:{continued_after_id:"native.page/8"}}),{status:200}));
  await client.providerModels("catalog.main",7,"native.page/8");
  expect(String(request.mock.calls.at(-1)?.[0])).toBe("/api/nana-space/v2/providers/models?provider_profile_id=catalog.main&profile_revision=7&after_id=native.page%2F8");
  await expect(client.providerModels("catalog.main",7,"native.page/8")).rejects.toThrow("PROVIDER_CATALOG_CONTINUATION_UNSUPPORTED");
  request.mockImplementationOnce(async () => new Response(JSON.stringify({...sample(),data:{continued_after_id:"model/previous:1"}}),{status:200}));
  await client.providerModels("catalog.main", 7, "model/previous:1");
  expect(String(request.mock.calls.at(-1)?.[0])).toBe(
    "/api/nana-space/v2/providers/models?provider_profile_id=catalog.main&profile_revision=7&after_id=model%2Fprevious%3A1",
  );
  const count=request.mock.calls.length;
  await expect(client.providerModels("catalog.main",7,"x&profile_revision=8")).rejects.toMatchObject({code:"PROVIDER_CATALOG_QUERY_REQUIRED"});
  expect(request.mock.calls.length).toBe(count);
  await expect(
    client.write("providers.command", {
      client_request_id: "new",
      idempotency_key: "new",
      expected_revision: 0,
      run_generation: "b".repeat(32),
      owner_epoch: 1,
      command: {
        operation: "DISABLE_PROVIDER",
        target_id: "provider.a",
        expected_revision: 5,
      },
    }),
  ).rejects.toMatchObject({ code: "UNKNOWN_VERIFY_ONLY" });
  expect(
    request.mock.calls.filter((x) =>
      String(x[0]).includes("providers/commands"),
    ),
  ).toHaveLength(1);
});

test("living projections use scoped GET routes and browser credential mutations never reach fetch", async () => {
  const request = vi.fn(async (_url: unknown) => new Response(JSON.stringify(sample()), {status: 200}));
  vi.stubGlobal("fetch", request);
  const client = new V2Client();
  await client.conversationHistory();
  await client.bilibiliHistory();
  await client.sharedLifeCandidates();
  await client.providerCredentials();
  expect(request.mock.calls.map(call => String(call[0]))).toEqual([
    "/api/nana-space/v2/conversation/history", "/api/nana-space/v2/platform/bilibili",
    "/api/nana-space/v2/life/shares", "/api/nana-space/v2/providers/credentials",
  ]);
  await expect(client.bindProviderCredential({provider_profile_id: "provider.a"}, true)).rejects.toMatchObject({code: "NATIVE_SECRET_INPUT_REQUIRED"});
  await expect(client.revokeProviderCredential({provider_profile_id: "provider.a"})).rejects.toMatchObject({code: "NATIVE_SECRET_INPUT_REQUIRED"});
  expect(request).toHaveBeenCalledTimes(4);
});

test("additive PERSONAL envelope is accepted while SECRET remains forbidden", () => {
  expect(envelope({...sample(), privacy_scope: ["PUBLIC", "PROJECT", "PERSONAL"]}).privacy_scope).toContain("PERSONAL");
  expect(() => envelope({...sample(), privacy_scope: ["PUBLIC", "SECRET"]})).toThrow("SCOPE_DENIED");
});

test("host runtime settings use the finite route and an uncertain POST is never retried", async()=>{
  const request=vi.fn(async(_url:unknown,options?:RequestInit)=>{
    if(options?.method==='POST')throw new TypeError('SYNTHETIC lost settings completion');
    return new Response(JSON.stringify(sample()),{status:200});
  });
  vi.stubGlobal('fetch',request);
  const client=new V2Client();await client.bootstrap();await client.providerRuntime();
  expect(String(request.mock.calls.at(-1)?.[0])).toBe('/api/nana-space/v2/providers/runtime');
  await expect(client.write('providers.runtime',{client_request_id:'budget',idempotency_key:'budget',
    expected_revision:0,run_generation:'b'.repeat(32),owner_epoch:1,provider_profile_id:'provider.runtime',
    profile_revision:1,configuration_revision:3,calls_per_day:6,calls_per_hour:4,per_provider_calls_per_day:6,
    output_tokens:1024,context_tokens:8192,per_call_reserved_cost_micro:500,consent:true})).rejects.toMatchObject({code:'UNKNOWN_VERIFY_ONLY'});
  expect(request).toHaveBeenCalledTimes(3);
  expect(String(request.mock.calls.at(-1)?.[0])).toBe('/api/nana-space/v2/providers/runtime');
  const body=JSON.parse(String(request.mock.calls.at(-1)?.[1]?.body));
  expect(body.consent).toBe(true);expect(body.configuration_revision).toBe(3);
});
