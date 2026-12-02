import { readProviderSettings } from "../../data/provider-center";
import { readinessLabel } from "../../data/readiness";

function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : {};
}

export function ProviderRouteStatus({ settings, provider }: { settings: unknown; provider: unknown }) {
  const saved = readProviderSettings(settings);
  const savedRoute = saved.routes.find(route => route.operation === "COGNITION");
  const savedModel = saved.models.find(model => model.id === savedRoute?.primary);
  const providerStatus = record(provider);
  const readiness = record(providerStatus.readiness);
  const state = readiness.state ?? providerStatus.state;
  const route = record(readiness.route);
  const inspected = route.operation === "COGNITION" &&
    typeof route.model_profile_id === "string" &&
    typeof route.remote_model_id === "string" && route.remote_model_id.length <= 96;
  const budget = record(readiness.budget);
  const calls = budget.calls_last_day;
  const dailyLimit = record(budget.limits).calls_per_day;
  const showBudget = Number.isSafeInteger(calls) && Number.isSafeInteger(dailyLimit);
  if (saved.state !== "CURRENT" && state === undefined) return null;

  return (
    <section className="v3-card" aria-label="对话模型运行状态">
      <h2>对话模型运行状态</h2>
      <div className="v3-tag-row">
        <span className="v3-tag">已保存的默认模型：{savedModel?.remoteModel ?? "未核实"}</span>
        {inspected && (
          <span className="v3-tag">Core 检查的模型：{String(route.remote_model_id)}
            {route.selection === "FALLBACK" ? "（备用）" : ""}
          </span>
        )}
      </div>
      <p>{readinessLabel(state)}</p>
      {savedModel && inspected && savedModel.id !== route.model_profile_id && (
        <p className="v3-muted">保存的默认与 Core 本次检查的模型不同。请核对路由和运行设置。</p>
      )}
      {showBudget && (
        <p className="v3-muted">过去 24 小时预算占用 {String(calls)} / {String(dailyLimit)} 次。实际费用请查服务商账单。</p>
      )}
    </section>
  );
}
