import { useState } from "react";
import { newProviderDraft, modelSetupPresets, type ProviderDraft } from "../../data/provider-center";

export type ModelSetupPhase = "NEW" | "RESUME" | "VERIFY" | "SAVED" | "BINDING_UNKNOWN";

interface Props {
  disabled: boolean;
  canBindCredential?: boolean;
  phase?: ModelSetupPhase;
  savedDraft?: ProviderDraft;
  onNew?: () => void;
  onSetup: (draft: ProviderDraft, status: (message: string) => void) => Promise<void>;
  onTest?: (status: (message: string) => void) => Promise<number | undefined>;
  catalogReadAfter?: number;
  catalogWaitSeconds?: number;
}

export function ModelSetup({
  disabled, canBindCredential = false, phase = "NEW", savedDraft, onNew,
  onSetup, onTest, catalogReadAfter = 0, catalogWaitSeconds = 0,
}: Props) {
  const [draft, setDraft] = useState<ProviderDraft>(() => savedDraft ?? newProviderDraft("deepseek"));
  const [status, setStatus] = useState("");
  const preset = modelSetupPresets.find((item) => item.id === draft.preset);
  const locked = disabled || phase !== "NEW";
  const address = (
    <label>
      API 地址
      <input required disabled={locked} type="url" autoCapitalize="none" spellCheck={false}
        value={draft.baseUrl} placeholder="https://服务商提供的地址"
        onChange={(event) => setDraft({ ...draft, baseUrl: event.target.value })} />
    </label>
  );
  const submitLabels: Record<ModelSetupPhase, string> = {
    NEW: canBindCredential ? "保存并设为对话模型" : "保存模型配置",
    RESUME: "继续配置",
    VERIFY: "核验并继续配置",
    BINDING_UNKNOWN: "核验现有凭据并继续",
    SAVED: "模型配置已保存",
  };

  return (
    <section className="next-setup v3-card">
      <h2>选择适合的认知模型</h2>
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!disabled && phase !== "SAVED") void onSetup(draft, setStatus);
      }}>
        <label>
          服务商
          <select value={draft.preset} disabled={locked} onChange={(event) => {
            setDraft(newProviderDraft(event.target.value));
            setStatus("");
          }}>
            {modelSetupPresets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id === "compatible" ? "自定义 OpenAI-compatible" : item.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          模型名称
          <input required disabled={locked} autoCapitalize="none" spellCheck={false}
            value={draft.modelId} placeholder="填写服务商提供的 Model ID"
            onChange={(event) => setDraft({ ...draft, modelId: event.target.value })} />
        </label>
        {draft.preset === "deepseek" && phase === "NEW" && (
          <div className="next-setup-credential">
            <button type="button" className="v3-button soft" disabled={locked}
              aria-pressed={draft.modelId === "deepseek-flash"}
              onClick={() => setDraft({ ...draft, modelId: "deepseek-flash" })}>
              使用 DeepSeek Flash
            </button>
          </div>
        )}
        {preset?.baseUrl ? (
          <details className="next-setup-address" key={draft.preset}
            open={draft.baseUrl !== preset.baseUrl || undefined}>
            <summary><span>修改 API 地址</span><code>{draft.baseUrl}</code></summary>
            {address}
          </details>
        ) : <div className="next-setup-address">{address}</div>}
        <small className="next-setup-credential">
          {canBindCredential ? "保存过程中会打开手机安全输入框，请在该窗口粘贴 API Key。"
            : "可先保存服务商和模型。API Key 需要在已授权手机上绑定，然后再选择默认模型。"}
        </small>
        <button type="submit" className="v3-button primary" disabled={disabled || phase === "SAVED"}>
          {submitLabels[phase]}
        </button>
      </form>
      <div className="next-setup-actions">
        {phase === "SAVED" && onTest && (
          <button type="button" className="v3-button" disabled={disabled || catalogWaitSeconds > 0}
            onClick={() => { if (Date.now() >= catalogReadAfter) void onTest(setStatus); }}>
            {catalogWaitSeconds > 0 ? `${catalogWaitSeconds} 秒后可再次检查` : "检查模型目录连接"}
          </button>
        )}
        {(phase === "SAVED" || phase === "RESUME") && onNew && (
          <button type="button" className="v3-button" disabled={disabled} onClick={onNew}>新建另一组配置</button>
        )}
      </div>
      <p className="next-setup-status" role="status">{status}</p>
    </section>
  );
}
