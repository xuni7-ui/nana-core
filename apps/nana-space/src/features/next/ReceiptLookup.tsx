import { useState } from "react";
import { object } from "../../data/v2";
import type { Completion, Envelope } from "../../data/v2.generated";

const completionLabels: Record<Completion, string> = {
  REQUESTED: "已请求", ADMITTED: "已受理", RUNNING: "处理中",
  VERIFIED: "已核验", REJECTED: "已拒绝", FAILED: "执行失败",
  UNKNOWN: "待核验", REVOKED: "已撤回",
};

export function ReceiptLookup({connected, read}: {
  connected: boolean;
  read: (id: string) => Promise<Envelope>;
}) {
  const [id, setId] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{state: string; dispatched: boolean; code?: string}>();

  const check = async () => {
    const key = id.trim();
    if (!connected || pending || !key) return;
    setResult(undefined);
    setError("");
    setPending(true);
    try {
      const data = object((await read(key)).data);
      if (data.receipt_id !== key || typeof data.dispatch_happened !== "boolean" ||
        typeof data.state !== "string" || !Object.hasOwn(completionLabels, data.state)) {
        setError("宿主未返回可核验的回执，请核对原请求编号。");
        return;
      }
      const code = typeof data.error === "string" && /^[A-Z0-9_]{1,96}$/.test(data.error) ? data.error : undefined;
      setResult({state: completionLabels[data.state as Completion], dispatched: data.dispatch_happened, code});
    } catch {
      setError("未能核验此编号。请检查原请求编号、连接及当前会话权限。");
    } finally {
      setPending(false);
    }
  };

  return <section className="v3-card" aria-labelledby="receipt-lookup-title">
    <h2 id="receipt-lookup-title">按编号核验操作</h2>
    <p className="v3-muted">输入原请求编号，在宿主的回执记录中查询状态。</p>
    <form className="next-console-tools" onSubmit={event => { event.preventDefault(); void check(); }}>
      <input aria-label="原请求编号" value={id} placeholder="原请求编号" maxLength={96}
        autoCapitalize="none" autoComplete="off" spellCheck={false} disabled={!connected || pending}
        onChange={event => {setId(event.target.value);setResult(undefined);setError("");}} />
      <button type="submit" className="v3-button soft" disabled={!connected || pending || !id.trim()}>
        {pending ? "正在核验…" : "核验原请求"}
      </button>
    </form>
    {error && <p role="status">{error}</p>}
    {result && <dl className="v3-facts" role="status">
      <div><dt>核验状态</dt><dd>{result.state}</dd></div>
      <div><dt>原操作派发</dt><dd>{result.dispatched ? "已派发" : "未派发"}</dd></div>
      {result.code && <div><dt>原因</dt><dd>{result.code}</dd></div>}
    </dl>}
  </section>;
}
