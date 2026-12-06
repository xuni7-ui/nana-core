import { newProviderDraft, modelSetupPresets, readProviderSettings, type ProviderDraft } from "../../data/provider-center";
import type { ModelCatalogPage } from "../../data/model-catalog";
import { currentProviderCredentialState, vaultMetadata } from "../../data/living";

export type ModelSetupPhase = "NEW" | "CHOOSE_MODEL" | "REVIEW_MODEL" | "RESUME" | "VERIFY" | "SAVED" | "BINDING_UNKNOWN";

interface Props {
  disabled: boolean;
  canBindCredential?: boolean;
  savedCredentials?: {settings: unknown; status: unknown};
  phase?: ModelSetupPhase;
  draft: ProviderDraft;
  onDraftChange: (draft: ProviderDraft) => void;
  status: string;
  onStatusChange: (message: string) => void;
  onNew?: () => void;
  onSetup: (draft: ProviderDraft, status: (message: string) => void) => Promise<void>;
  onTest?: (status: (message: string) => void, afterId?: string) => Promise<number | undefined>;
  catalogReadAfter?: number;
  catalogWaitSeconds?: number;
  catalog?: ModelCatalogPage;
  onRequestHostAccess?: () => void;
  candidatePreflight?: boolean | string;
  candidateReady?: boolean;
}

function SavedCredentialStatus({settings, status}: NonNullable<Props["savedCredentials"]>) {
  const view = readProviderSettings(settings);
  const providers = view.providers.filter(provider => provider.locality === "REMOTE");
  const vault = vaultMetadata(status);
  return <section className="next-setup-saved-keys" aria-label="已保存服务商的 API Key 状态" aria-live="polite">
    <p>API Key 不回显。这里显示宿主当前的保存状态。下方表单用于新建配置。</p>
    {view.state !== "CURRENT" ? <p>API Key 保存状态待核验。</p> : providers.length === 0 ? <p>暂无需要 API Key 的已保存服务商。</p> :
      <ul>{providers.map(provider => {
        const state = !vault?.configured || !vault.persistent || provider.revision === undefined || view.revision === undefined ? undefined
          : currentProviderCredentialState(status, provider.id, provider.revision, view.revision);
        const label = state === "AVAILABLE" ? "宿主已保存 API Key"
          : state === "MISSING" || state === "UNCONFIGURED" ? "宿主未保存 API Key"
          : "API Key 保存状态待核验";
        return <li key={provider.id}>{provider.name} · {label}</li>;
      })}</ul>}
  </section>;
}

export function ModelSetup({
  disabled, canBindCredential = false, phase = "NEW", draft, onDraftChange, onNew,
  status, onStatusChange: setStatus,
  onSetup, onTest, catalogReadAfter = 0, catalogWaitSeconds = 0, catalog, onRequestHostAccess,
  candidatePreflight, candidateReady = false, savedCredentials,
}: Props) {
  const preset = modelSetupPresets.find((item) => item.id === draft.preset);
  const locked = disabled || phase !== "NEW";
  const choosing = phase === "CHOOSE_MODEL";
  const showModel = choosing || !canBindCredential || phase === "SAVED" || phase === "REVIEW_MODEL";
  const modelId = draft.modelId.trim();
  const availableInCatalog = catalog?.models.includes(modelId) === true;
  const address = (
    <label>
      API 地址
      <input required disabled={locked} type="url" autoCapitalize="none" spellCheck={false}
        value={draft.baseUrl} placeholder="https://服务商提供的地址"
        onChange={(event) => onDraftChange({ ...draft, baseUrl: event.target.value })} />
    </label>
  );
  const submitLabels: Record<ModelSetupPhase, string> = {
    NEW: canBindCredential ? "继续，绑定 API Key" : "保存模型配置",
    CHOOSE_MODEL: availableInCatalog
      ? candidatePreflight === true ? "保存候选并预检"
        : candidatePreflight === false ? "保存候选，等待预检" : "保存并设为对话模型"
      : "保存模型，保留当前默认",
    REVIEW_MODEL: candidateReady ? "设为默认对话模型" : "重新预检候选",
    RESUME: "继续配置",
    VERIFY: "核验并继续配置",
    BINDING_UNKNOWN: "核验现有凭据并继续",
    SAVED: "模型配置已保存",
  };

  return (
    <section className="next-setup v3-card" id="model-setup" tabIndex={-1} aria-label="模型配置向导">
      <h2>选择适合的认知模型</h2>
      {phase === "NEW" && savedCredentials && <SavedCredentialStatus {...savedCredentials} />}
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!disabled && phase !== "SAVED") void onSetup(draft, setStatus);
      }}>
        <label>
          服务商
          <select value={draft.preset} disabled={locked} onChange={(event) => {
            onDraftChange(newProviderDraft(event.target.value));
            setStatus("");
          }}>
            {modelSetupPresets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id === "compatible" ? "自定义 OpenAI-compatible" : item.name}
              </option>
            ))}
          </select>
        </label>
        {choosing && Boolean(catalog?.models.length) && (
          <label>
            服务商模型目录
            <select disabled={disabled} value={availableInCatalog ? modelId : ""}
              onChange={(event) => {
                if (event.target.value) onDraftChange({ ...draft, modelId: event.target.value });
              }}>
              <option value="">请选择，或在下方手动填写</option>
              {catalog?.models.map((id) => <option key={id} value={id}>{id}</option>)}
            </select>
          </label>
        )}
        {showModel && <label>
          模型名称
          <input required disabled={disabled || (!choosing && phase !== "NEW")} autoCapitalize="none" spellCheck={false}
            value={draft.modelId} placeholder="填写服务商提供的 Model ID"
            onChange={(event) => onDraftChange({ ...draft, modelId: event.target.value })} />
        </label>}
        {draft.preset === "deepseek" && (choosing || (!canBindCredential && phase === "NEW")) && (
          <div className="next-setup-credential">
            <button type="button" className="v3-button soft" disabled={disabled}
              aria-pressed={draft.modelId === "deepseek-flash"}
              onClick={() => onDraftChange({ ...draft, modelId: "deepseek-flash" })}>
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
          {choosing ? "宿主有已绑定的 API Key，安全窗口不会回显。目录用于核对连接与模型名称。手填目录外的模型时，当前默认模型保持不变。"
            : canBindCredential ? "手机安全窗口会打开，请在该窗口粘贴 API Key。"
            : "可先保存服务商和模型。API Key 需要在已授权手机上绑定，然后再选择默认模型。"}
        </small>
        <button type="submit" className="v3-button primary" disabled={disabled || phase === "SAVED"}>
          {submitLabels[phase]}
        </button>
      </form>
      <div className="next-setup-actions">
        {choosing && onRequestHostAccess && (
          <button type="button" className="v3-button" disabled={disabled} onClick={onRequestHostAccess}>
            前往授权此服务商
          </button>
        )}
        {(phase === "SAVED" || choosing) && onTest && (
          <button type="button" className="v3-button" disabled={disabled || catalogWaitSeconds > 0}
            onClick={() => { if (Date.now() >= catalogReadAfter) void onTest(setStatus); }}>
            {catalogWaitSeconds > 0 ? `${catalogWaitSeconds} 秒后可再次检查` : "检查模型目录连接"}
          </button>
        )}
        {choosing && catalog?.nextAfterId && onTest && (
          <button type="button" className="v3-button" disabled={disabled || catalogWaitSeconds > 0}
            onClick={() => { if (Date.now() >= catalogReadAfter) void onTest(setStatus, catalog.nextAfterId); }}>
            读取下一页模型
          </button>
        )}
        {(phase === "SAVED" || phase === "RESUME" || phase === "REVIEW_MODEL") && onNew && (
          <button type="button" className="v3-button" disabled={disabled} onClick={onNew}>新建另一组配置</button>
        )}
      </div>
      <p className="next-setup-status" role="status">{status}</p>
    </section>
  );
}
