import { useCallback, useEffect, useRef, useState } from "react";

import {
  Home,
  MessageCircle,
  Heart,
  Compass,
  BookOpen,
  Orbit,
  Leaf,
  Monitor,
  Activity,
  Settings,
  Menu,
  X,
  RefreshCw,
  LogOut,
  ShieldCheck,
  Sun,
  Moon,
  Bell,
  Smartphone,
  Search,
  ArrowUpRight,
  ChevronRight,
  Cloud,
  WifiOff,
  Sparkles,
  PlayCircle,
} from "lucide-react";
import type {
  Envelope,
  CommandRequest,
  MessageRequest,
  ProviderCommand,
} from "../data/v2.generated";
import {
  V2Client,
  V2Error,
  noteFailureState,
  livePages,
  object,
  writeBase,
  nativePort,
  isNative,
  type LivePage,
} from "../data/v2";
import { SubjectAvatar } from "../avatar/SubjectAvatar";

import { usePreferences } from "../app/preferences";
import "./v3/v3.css";
import {
  destinations,
  destination,
  sourcePage,
  navigationSpaces,
  type Destination,
} from "./v3/navigation";
import {
  HomeView,
  V3Card,
  Blank,
  RecordCards,
  LearningMethods,
  BackupView,
  ConnectionView,
  describeRuntime,
} from "./v3/LifeViews";
import { ChatPane, type Turn } from "./v3/ChatPane";
import { ModelSetup, type ModelSetupPhase } from "./next/ModelSetup";
import { mergeModelCatalog, readModelCatalog, type ModelCatalog } from "../data/model-catalog";
import { isUndispatchedModelRejection, readinessLabel } from "../data/readiness";
import { ProviderRuntimeSettings, type RuntimeBudgetInput } from "./next/ProviderRuntimeSettings";
import { ProviderRouteStatus } from "./next/ProviderRouteStatus";
import { DataConsole } from "./next/DataConsole";
import { ReceiptLookup } from "./next/ReceiptLookup";
import { HostReleaseControls } from "./next/HostReleaseControls";
import { SkillVersions } from "./next/SkillVersions";
import { newProviderDraft, readProviderSettings, type ProviderDraft } from "../data/provider-center";
import { providerCommand, modelCommand, routeCommand } from "../data/provider-commands";
import "./next/experience.css";
import { ModelCenter } from "./v3/ModelCenter";
import { MemoryCenter } from "./v3/MemoryCenter";
import { BilibiliView } from "./v3/BilibiliView";
import { NotificationInbox } from "./v3/NotificationInbox";
import { PlatformPanel } from "./v3/PlatformPanel";
import { mergeRetainedTurns, retainedTurns, pendingReceiptTurns, sharedCandidates, vaultMetadata, hasCurrentProviderCredential, sequenceTextWireBytes, sequenceReceiptTurns, messageReceiptTurns } from "../data/living";
import { languageFeedbackSample, languageFeedbackResponseBinding, reviewableResponse, type FeedbackChoice } from "../data/feedback";
const v3Icons = {
  home: Home,
  chat: MessageCircle,
  memories: Heart,
  room: Moon,
  journal: BookOpen,
  goals: Compass,
  world: Orbit,
  bilibili: PlayCircle,
  growth: Leaf,
  models: Sparkles,
  notifications: Bell,
  devices: Monitor,
  backup: Cloud,
  runtime: Activity,
  settings: Settings,
};
type ChatInput = {id: ReturnType<typeof crypto.randomUUID>; input: string; retain: boolean;
  privacyClass: "PROJECT" | "PERSONAL"; version: number; bodyVersion: number; draftVersion: number; expiresAt: number};
type ActiveChat = {owner: object; item: ChatInput; admitted: boolean; claimed: boolean;
  stopped: boolean; pending: Promise<void> | null; requireModel: boolean};
const hostControlLabels = {
  START: "启动原主体", STOP: "停止 Core", RESTART: "重启并核验同一身份", BACKUP: "一致性备份",
  UPGRADE: "切换版本", ROLLBACK: "回退版本",
};
const immediateHostControls = ["START", "STOP", "RESTART", "BACKUP"] as const;
type HostControl = keyof typeof hostControlLabels;
const recoveryLabels = {...hostControlLabels, PROVIDER_CONFIGURATION: "保存模型配置",
  PROVIDER_RUNTIME_CONFIGURATION: "保存模型运行预算"};
type RecoverableOperation = keyof typeof recoveryLabels;
type RuntimeBudgetContext = {revision:number; ownerEpoch:number; run:string; providerId:string; profileRevision:number};
type RuntimeBudgetAttempt = RuntimeBudgetContext & {id:string};
type HostAttempt = {id: string; operation: RecoverableOperation; releaseId?: string; budget?: RuntimeBudgetContext};
const hostProgressLabels = {
  SUBMITTING: "正在提交，等待宿主回执。",
  REQUESTED: "原回执：已登记。",
  ADMITTED: "原回执：已受理。",
  RUNNING: "原回执：正在执行。",
  UNKNOWN: "结果未知，待核验。",
};
type HostProgress = keyof typeof hostProgressLabels;
type HostRecovery = HostAttempt & {checking: boolean; error?: string; progress?: HostProgress; dispatched?: boolean};
function hostReceiptProgress(state: unknown) {
  if (state === "REQUESTED" || state === "ADMITTED" || state === "RUNNING" || state === "UNKNOWN") return state;
}
const isTerminalReceipt = (state: unknown) =>
  ["VERIFIED", "REJECTED", "FAILED", "REVOKED"].includes(String(state));
const isUnsettledLocalReceipt = (turn: Turn) =>
  !turn.restored && (turn.state === "UNKNOWN" || turn.state === "GROUP_PENDING");
const hostAttemptStorageKey = "nana-space.host-attempt.v1";
const hostAttemptLimit = 8;
const hostAttemptScope = (b: Envelope) => JSON.stringify([b.realm, b.subject_id, b.lineage_binding, b.session_generation]);
function sameChatReceiptBinding(before: Envelope, after: Envelope) {
  return hostAttemptScope(before) === hostAttemptScope(after) && before.owner_epoch === after.owner_epoch &&
    before.run_generation === after.run_generation && before.privacy_scope.join(",") === after.privacy_scope.join(",");
}
function readRuntimeBudgetContext(raw: unknown): RuntimeBudgetContext | undefined {
  const {revision, ownerEpoch, run, providerId, profileRevision} = object(raw);
  if (typeof revision === "number" && Number.isSafeInteger(revision) && revision > 0 &&
    typeof ownerEpoch === "number" && Number.isSafeInteger(ownerEpoch) && ownerEpoch >= 0 &&
    typeof run === "string" && /^[a-f0-9]{32}$/.test(run) &&
    typeof providerId === "string" && /^[a-z][a-z0-9._-]{0,128}$/.test(providerId) &&
    typeof profileRevision === "number" && Number.isSafeInteger(profileRevision) && profileRevision > 0)
    return {revision, ownerEpoch, run, providerId, profileRevision};
}
function readHostAttempts(scope: string): HostAttempt[] {
  try {
    const saved = JSON.parse(sessionStorage.getItem(hostAttemptStorageKey) ?? "null");
    if (!saved || saved.scope !== scope || !Array.isArray(saved.attempts)) return [];
    return saved.attempts.slice(-hostAttemptLimit).flatMap((raw: unknown) => {
      const row = object(raw);
      return typeof row.id === "string" && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(row.id) &&
        typeof row.operation === "string" && Object.hasOwn(recoveryLabels, row.operation)
        ? [{id: row.id, operation: row.operation as RecoverableOperation,
          budget: row.operation === "PROVIDER_RUNTIME_CONFIGURATION" ? readRuntimeBudgetContext(row.budget) : undefined,
          releaseId: typeof row.releaseId === "string" && /^[a-z0-9][a-z0-9._-]{0,63}$/.test(row.releaseId)
            ? row.releaseId : undefined}] : [];
    });
  } catch { return []; }
}
function storeHostAttempts(scope: string, attempts: HostAttempt[]) {
  try {
    if (attempts.length) sessionStorage.setItem(hostAttemptStorageKey, JSON.stringify({scope, attempts}));
    else sessionStorage.removeItem(hostAttemptStorageKey);
  } catch { /* The current tab still tracks pending requests when storage is disabled. */ }
}
function runtimeRestartFromReceipt(response: Envelope, attempt?: RuntimeBudgetAttempt): RuntimeBudgetContext | undefined {
  if(!attempt || response.owner_epoch!==attempt.ownerEpoch || response.run_generation!==attempt.run)return;
  const receipt=object(response.data);
  if(receipt.receipt_id!==attempt.id || receipt.operation!=="PROVIDER_RUNTIME_CONFIGURATION" ||
    receipt.state!=="VERIFIED" || receipt.dispatch_happened!==true)return;
  const result=object(receipt.result ?? {});
  if(result.provider_profile_id===attempt.providerId && result.profile_revision===attempt.profileRevision &&
    result.configuration_revision===attempt.revision && result.restart_required===true && result.runtime_applied===false){
    const {revision, ownerEpoch, run, providerId, profileRevision} = attempt;
    return {revision, ownerEpoch, run, providerId, profileRevision};
  }
}
const v3Descriptions: Partial<Record<Destination, string>> = {
  memories: "那些被记住的片刻，每一条都值得有来处。",
  models: "认知资源可以更换，主体身份与经历保持连续。",
  settings: "把窗口调得舒服一点，把边界看得清楚一点。",
  devices: "很多扇窗，通向同一个持续的主体。",
  backup: "可靠的备份，保护同一个主体的连续性。",
};
const maintenanceEntryUnavailable =
  "此 Space 未配置独立维护入口。请用管理员提供且已授权的入口做独立诊断。恢复须另行确认。";
const reasons: Record<string, string> = {
  INVALID_IDENTITY: "主体或谱系不匹配，已清除当前视图。",
  SESSION_REQUIRED: "请先登录。",
  SESSION_REVOKED: "会话已撤销或更新，请重新连接。",
  SESSION_REPLACED: "此标签页的登录已被另一会话替换，原草稿已清除。请重新登录。",
  SESSION_DENIED: "登录未通过。",
  SCOPE_DENIED: "此会话没有这项权限。",
  ORIGIN_DENIED: "来源不匹配，连接已拒绝。",
  UNKNOWN_VERIFY_ONLY: "请求结果未知，请核验原回执，不要重复发送。",
  STREAM_INTERRUPTED_VERIFY_ONLY: "回复传输中断，请核验原回执；不会重复发送。",
  INVALID_STREAM: "这次回复传输未能核验，请查看原回执。",
  RECEIPT_ACTIVE_CAPACITY: "当前仍有多项操作处理中，请稍后查看原回执。",
  REVISION_CONFLICT: "状态已更新，请刷新后重新确认。",
  PROVIDER_CONFIG_REVISION_CONFLICT: "模型配置已更新，请刷新后重新确认。",
  CONFIGURATION_UNAVAILABLE: "暂时读取不到模型配置，请刷新后重试。",
  PROVIDER_VAULT_REVISION_CONFLICT: "凭据状态已更新，请刷新后重新确认。",
  PROVIDER_VAULT_REVISION_REQUIRED: "尚未取得保险库的当前状态，请刷新后重新确认。",
  PROVIDER_HOST_NOT_AUTHORIZED: "该服务地址尚未得到宿主网络授权，请由运行负责人确认。",
  PROVIDER_CATALOG_AUTH: "服务商未接受凭据，请检查 API Key 和账户权限。",
  PROVIDER_CATALOG_HTTP: "服务商暂时无法返回模型列表，也可以手动填写模型名称。",
  PROVIDER_CATALOG_UNAVAILABLE: "模型列表读取未完成，请检查连接后手动重试。",
  PROVIDER_CATALOG_PROTOCOL_UNSUPPORTED: "该供应商暂不支持自动读取，请直接填写模型名称。",
  PROVIDER_CATALOG_WAIT: "刚刚已读取过模型列表，请稍等几秒。",
  PROVIDER_CATALOG_FORMAT: "服务商返回的列表格式不兼容，请直接填写模型名称。",
  PROVIDER_CATALOG_BOUND: "服务商列表超出单次读取范围，请手动填写模型名称。",
  PROVIDER_CATALOG_QUERY_REQUIRED: "模型分页信息无效，请重新读取列表。",
  PROVIDER_RUNTIME_CONFIGURATION_DISABLED: "宿主尚未开放运行预算设置。",
  PROVIDER_CANDIDATE_READINESS_UNAVAILABLE: "当前 Core 无法核对候选模型的运行条件。",
  LIFE_CONFIG_REVISION_CONFLICT: "运行配置已变化，请刷新核对后重新选择。",
  PROVIDER_RUNTIME_PROFILE_UNSUPPORTED: "请选择已启用且具有当前协议适配的远程服务商。",
  PROVIDER_CATALOG_MODEL_INVALID: "模型列表包含不兼容项目，已停止读取；可以手动填写模型名称。",
  PROVIDER_CATALOG_CONTINUATION_UNSUPPORTED: "当前客户端暂不支持目录续页，请更新客户端或手动填写模型名称。",
  SECRET_UNAVAILABLE: "尚未绑定可用的服务商凭据。",
  MEMORY_SEARCH_NARROW_QUERY: "这次查找范围太大，请换一个更具体的词句。",
  MEMORY_ARCHIVE_UNAVAILABLE: "归档记忆暂时无法读取，请稍后重试。",
  MEMORY_NOTE_REJECTED:"这条备注未获核验；请检查来源、保存范围和当前版本。不要重复提交原请求。",
  MEMORY_NOTE_TARGET_STALE:"这条备注已经变化或被撤回。请刷新后选择当前版本再更新，原请求未执行。",
  MEMORY_NOTE_TARGET_DENIED:"只能更新你保存的备注；原始经历和外部来源请通过原有纠错或撤回流程处理。",
  MEMORY_NOTE_PRIVACY_DOWNGRADE_DENIED:"更新不能降低原备注的隐私范围。",
  SURFACE_PERSONAL_RETENTION_NOT_AUTHORIZED:"当前入口尚未授权保存私人内容，请联系运行负责人确认，或选择已允许的保存范围。",
  SOURCE_CHANGED_REFRESH_REQUIRED: "记忆来源已更新，请刷新后重新查找。",
  PROVIDER_SETUP_CHANGED: "已保存的服务商或模型已被修改，请在下方核对后显式新建配置。",
  NATIVE_SECRET_INPUT_REQUIRED: "请在已配对的手机上管理安全凭据。",
  CORE_ALREADY_OWNED: "Core 已有运行 owner。",
  CORE_OWNER_PENDING_NO_RETRY: "已有启动进程尚待核验，不会重复启动。",
  CORE_UNAVAILABLE: "Core 暂不可用。",
  CONNECTION_LOST: "连接已断开，当前数据已清除。",
  STALE_EPOCH: "Core 运行代际已变化，请刷新。",
  STALE_RUN_NO_REPLAY: "网关已更新，旧请求不重放。",
  CAPABILITY_UNAVAILABLE: "此能力尚不可用。",
  AUTH_RATE_LIMIT: "尝试过于频繁，请稍后再试。",
  PAIRING_REQUIRED: "请先为这台手机配对。",
  NETWORK_OR_EXECUTION_UNKNOWN:
    "无法确认连接结果。请检查服务器 HTTPS 地址和网络是否可达；若已提交配对，请先在管理端核验设备状态，不要重复提交旧码。",
  HTTPS_ORIGIN_REQUIRED:
    "请输入完整 HTTPS 地址（域名和端口，不含路径、账号或参数）。",
  PAIRING_INPUT_INVALID:
    "请检查四个字段，并使用宿主生成的完整一次性设备配对码。",
  PAIRING_DENIED:
    "配对码无效、过期或已使用。请在管理端核验设备状态，必要时生成新码。",
};
function explain(e: unknown, context?: "password-login") {
  const code =
    e instanceof V2Error
      ? e.code
      : e instanceof Error
        ? e.message
        : "REQUEST_UNKNOWN";
  if (context === "password-login") {
    if (code === "SESSION_DENIED")
      return "登录未通过。请核对服务器口令，或向管理员获取当前口令。";
    if (code === "SESSION_REQUIRED" || code === "SESSION_REVOKED")
      return "登录会话已失效。请重新输入当前口令后登录。";
    if (["UNKNOWN_VERIFY_ONLY", "CONNECTION_LOST", "NETWORK_OR_EXECUTION_UNKNOWN"].includes(code))
      return "未能确认登录结果。请检查网络和服务器地址，恢复后再手动登录。";
  }
  return (
    reasons[code] ||
    `未完成：${/^[A-Z_]{1,96}$/.test(code) ? code : "连接或结果未知"}`
  );
}
const memoryProjectionIssues: Partial<Record<Envelope["coverage"], string>> = {
  STALE: "记忆来源已更新，请重新读取记忆。",
  BLOCKED_SCOPE: "当前会话没有读取这些记忆的权限。",
  UNKNOWN: "记忆读取结果待确认，请稍后重试。",
  UNAVAILABLE: "宿主暂时无法读取记忆视图，请稍后重试。",
};
function isConnectionReadFailure(e: unknown) {
  return e instanceof V2Error && ["CONNECTION_LOST", "NETWORK_OR_EXECUTION_UNKNOWN"].includes(e.code);
}
function route(): Destination {
  return destination(location.hash.slice(1));
}
function text(v: unknown) {
  return typeof v === "string"
    ? v
    : typeof v === "number" || typeof v === "boolean"
      ? String(v)
      : "UNKNOWN";
}
type ModelSetupProgress = {
  draft: ProviderDraft; suffix: string; pid: string; mid: string; step: number;
  submitted?: boolean; pendingId?: string; providerRevision?: number;
  credentialBound: boolean; bindingUncertain: boolean; credentialRecovered?: boolean;
  nativeSetup: boolean; modelSelected?: boolean; activateAfterSave?: boolean; catalog?: ModelCatalog;
  checkBeforeActivation: boolean; approvedPreflightRevision?: number;
};
export function LiveSpace() {
  const client = useRef(new V2Client());
  const sessionVersion = useRef(0);
  const routeVersion = useRef(0);
  const pageName = useRef<Destination>(route());
  const readVersion = useRef(0);
  const [page, setPage] = useState<Destination>(route);
  const [bootstrap, setBootstrap] = useState<Envelope | null>(null);
  const [snapshot, setSnapshot] = useState<Envelope | null>(null);
  const [unverifiedMemoryBinding, setUnverifiedMemoryBinding] = useState<Envelope>();
  const [identity, setIdentity] = useState("");
  const [password, setPassword] = useState("");
  const [base, setBase] = useState("");
  const [code, setCode] = useState("");
  const [usePairCode, setUsePairCode] = useState(false);
  const [deviceName, setDeviceName] = useState("这台安卓手机");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [priorityBusy, setPriorityBusy] = useState(false);
  const priorityPending = useRef(false);
  const writePending = useRef(false);
  useEffect(() => { writePending.current = busy; }, [busy]);
  const [nav, setNav] = useState(false);
  const [draft, setDraft] = useState("");
  const draftVersion = useRef(0);
  const editDraft = (value: string) => {
    draftVersion.current++;
    setDraft(value);
  };
  const [personalDraft, setPersonalDraft] = useState(false);
  const [rememberDraft, setRememberDraft] = useState(false);
  // Opt-in for this authenticated connection only; never persisted on the device.
  const [rememberConnection, setRememberConnection] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [chatResumeRequested, setChatResumeRequested] = useState(false);
  const chatResumeRunning = useRef(false);
  const chatReceiptReads = useRef(new Set<string>());
  const [pairOffer, setPairOffer] = useState("");
  const offerVersion = useRef(0);
  const [offerBusy, setOfferBusy] = useState(false);
  const [pairManagement, setPairManagement] = useState(false);
  const [pairPrivate, setPairPrivate] = useState(false);
  const [devices, setDevices] = useState<Record<string, unknown>[]>([]);
  const [backupStatus, setBackupStatus] = useState<Record<
    string,
    unknown
  > | null>(null);
  const [biliSnapshot, setBiliSnapshot] = useState<unknown>(null);
  const [notificationInbox, setNotificationInbox] = useState<Record<string, unknown> | null>(null);
  const [sharedSnapshot, setSharedSnapshot] = useState<unknown>(null);
  const [credentialStatus, setCredentialStatus] = useState<unknown>(null);
  const [providerRuntime, setProviderRuntime] = useState<unknown>(null);
  const [runtimeRestart, setRuntimeRestart] = useState<RuntimeBudgetContext>();
  const runtimeBudgetAttempt = useRef<RuntimeBudgetAttempt | undefined>(undefined);
  const runtimeBudgetPending = useRef<number | null>(null);
  const modelSetupProgress = useRef<ModelSetupProgress | null>(null);
  const modelSetupPending = useRef<number | null>(null);
  const [modelSetupDraft, setModelSetupDraft] = useState(() => newProviderDraft("deepseek"));
  const editedModelSetupDraft = useRef<ProviderDraft | null>(null);
  const expiredModelSetupDraft = useRef<{draft: ProviderDraft; binding: Envelope; watermark: string} | null>(null);
  const editModelSetupDraft = (draft: ProviderDraft) => {
    editedModelSetupDraft.current = draft;
    setModelSetupDraft(draft);
  };
  const [modelSetupStatus, setModelSetupStatus] = useState("");
  const [modelSetupPhase,setModelSetupPhase] = useState<ModelSetupPhase>("NEW");
  const [modelSetupCandidateReady,setModelSetupCandidateReady] = useState(false);
  const [modelSetupCatalog,setModelSetupCatalog] = useState<ModelCatalog>();
  const [modelSetupHostBlocked,setModelSetupHostBlocked] = useState(false);
  const [runtimeSetupTarget,setRuntimeSetupTarget] = useState<{ id: string; visit: number }>();
  const [modelSetupGeneration,setModelSetupGeneration] = useState(0);
  // The BFF rate limit is shared by both model setup surfaces.
  const catalogRequestPending = useRef<object | null>(null);
  const [catalogReading, setCatalogReading] = useState(false);
  const [catalogReadAfter, setCatalogReadAfter] = useState(0);
  const [catalogClock, setCatalogClock] = useState(0);
  const catalogWaitSeconds = Math.ceil(Math.max(0, catalogReadAfter - catalogClock) / 1000);
  useEffect(() => {
    const remaining = catalogReadAfter - Date.now();
    if (remaining <= 0) return;
    const timer = window.setTimeout(() => setCatalogClock(Date.now()), Math.min(1000, remaining));
    return () => window.clearTimeout(timer);
  }, [catalogReadAfter, catalogClock]);
  const noteCatalogCooldown = (delay?: number) => {
    if (delay === undefined || delay <= 0) return;
    const now = Date.now();
    setCatalogClock(now);
    setCatalogReadAfter(previous => Math.max(previous, now + delay));
  };
  const clearModelSetup = useCallback((keepExpiredDraft = false) => {
    if (!keepExpiredDraft) expiredModelSetupDraft.current = null;
    editedModelSetupDraft.current = null;
    modelSetupProgress.current=null;setModelSetupPhase("NEW");
    setModelSetupDraft(newProviderDraft("deepseek"));
    setModelSetupStatus("");
    setModelSetupCatalog(undefined);
    setModelSetupCandidateReady(false);
    setModelSetupHostBlocked(false);
    setRuntimeSetupTarget(undefined);
    catalogRequestPending.current=null;setCatalogReading(false);
    setModelSetupGeneration(value=>value+1);
  }, []);
  const [receipt, setReceipt] = useState<Record<string, unknown> | null>(null);
  const [hostRecovery, setHostRecovery] = useState<HostRecovery[]>([]);
  const [hostConfirming, setHostConfirming] = useState(0);
  const hostAttempts = useRef<{scope: string; attempts: HostAttempt[]}>({scope: "", attempts: []});
  const clearHostAttempts = useCallback(() => {
    hostAttempts.current = {scope: "", attempts: []};
    storeHostAttempts("", []);
    setHostRecovery(current => current.length ? [] : current);
  }, []);
  const updateHostAttempts = (id: string, operation?: RecoverableOperation, releaseId?: string, budget?: RuntimeBudgetContext) => {
    const current = hostAttempts.current;
    if (!current.scope) return;
    const updated = current.attempts.filter(attempt => attempt.id !== id);
    if (operation) updated.push({id, operation, releaseId, budget});
    const attempts = updated.slice(-hostAttemptLimit);
    current.attempts = attempts;
    storeHostAttempts(current.scope, attempts);
    setHostRecovery(rows => attempts.map(attempt =>
      rows.find(row => row.id === attempt.id) ?? {...attempt, checking: false},
    ));
  };
  const markHostRecovery = (id: string, update: Partial<Pick<HostRecovery, "checking" | "error" | "progress" | "dispatched">>) => {
    setHostRecovery(rows => rows.map(row => row.id === id ? {...row, ...update} : row));
  };
  const [notifications, setNotifications] =
    useState("未请求系统通知权限；后台推送未资格");
  const [browsing, setBrowsing] = useState(false);
  const [notice, setNotice] = useState("");
  const [settingsSearch, setSettingsSearch] = useState("");
  const [navigationSearch, setNavigationSearch] = useState("");
  const [styleDraft, setStyleDraft] = useState<string[]>([]);
  const [latency, setLatency] = useState<number | null>(null);
  const navRef = useRef<HTMLElement>(null),
    navButton = useRef<HTMLButtonElement>(null);
  const current = useRef<Envelope | null>(null);
  const privacy = useRef("");
  const bodyGeneration = useRef(0);
  const chatInputs = useRef<ChatInput[]>([]);
  const chatDrain = useRef<object | null>(null);
  const activeChat = useRef<ActiveChat | null>(null);
  const [waitingInputs, setWaitingInputs] = useState(0);
  const clearQueuedInputs = useCallback((keepDrain = false) => {
    chatInputs.current = []; setWaitingInputs(0);
    setTurns(xs => xs.filter(turn => turn.state !== "WAITING_LOCAL"));
    if (!keepDrain && chatDrain.current) {
      activeChat.current = null;
      chatDrain.current = null; writePending.current = false; setBusy(false);
    }
  }, []);
  useEffect(() => {
    if (!chatInputs.current.length) return;
    const deadline = Math.min(...chatInputs.current.map(item => item.expiresAt));
    const timer = setTimeout(() => {
      const now = performance.now();
      const expired = new Set<string>(chatInputs.current.filter(item => item.expiresAt <= now).map(item => item.id));
      if (!expired.size) return;
      chatInputs.current = chatInputs.current.filter(item => !expired.has(item.id));
      setWaitingInputs(chatInputs.current.length);
      setTurns(xs => xs.map(turn => expired.has(turn.id) ? {id: turn.id, input: "", state: "LOCAL_EXPIRED"} : turn));
    }, Math.max(1, Math.ceil(deadline - performance.now())));
    return () => clearTimeout(timer);
  }, [waitingInputs]);
  useEffect(() => () => {
    chatInputs.current = []; chatDrain.current = null; activeChat.current = null; sessionVersion.current++;
  }, []);
  const previousRun = useRef("");
  const [prefs, setPrefs] = usePreferences(false);
  // A separate display-only key survives older clients rewriting their preferences.
  const [windowName, setWindowName] = useState(() => {
    try {
      const value = localStorage.getItem("nana-space.window-name.v1") || "Nana Space";
      return {value: value.replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 32), available:true};
    } catch { return {value:"Nana Space", available:false}; }
  });
  const updateWindowName = (input: string) => {
    const value = input.replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 32);
    try {
      if (!value.trim() || value.trim() === "Nana Space") localStorage.removeItem("nana-space.window-name.v1");
      else localStorage.setItem("nana-space.window-name.v1", value);
      setWindowName({value, available:true});
    } catch { setWindowName({value, available:false}); }
  };
  const productName = windowName.value.trim() || "Nana Space";
  useEffect(() => {
    const previous = document.title;
    document.title = productName;
    return () => { document.title = previous; };
  }, [productName]);
  const fail = useCallback((e: unknown, keepUnsentDraft = false, message = explain(e)) => {
    const binding = current.current;
    const webSessionError = !isNative() && binding !== null && e instanceof V2Error ? e.code : undefined;
    const expiredWeb = webSessionError === "SESSION_REVOKED" || webSessionError === "SESSION_REQUIRED";
    const replacedWeb = webSessionError === "SESSION_REPLACED";
    // Starting the wizard can fail during its read checks, before any write is attempted.
    // Keep only a never-submitted draft in this tab. Existing writes use their original receipts.
    if (binding && expiredWeb && !modelSetupProgress.current?.submitted && editedModelSetupDraft.current && privacy.current) {
      expiredModelSetupDraft.current = {draft: editedModelSetupDraft.current, binding, watermark: privacy.current};
    }
    setError(message);
    setSnapshot(null);
    setPairOffer("");
    offerVersion.current++;
    setOfferBusy(false);
    setDevices([]);
    setTurns(turns => keepUnsentDraft ? turns.filter(isUnsettledLocalReceipt)
      .map(({id, state, receiptId}) => ({id, state, receiptId, input:""})) : []);
    bodyGeneration.current++;
    clearQueuedInputs();
    if (!keepUnsentDraft) {
      privacy.current = "";
      setDraft("");
      setPersonalDraft(false);
    }
    setRememberDraft(false);
    setRememberConnection(false);
    setReceipt(null);
    setBackupStatus(null);
    setBiliSnapshot(null);
    setNotificationInbox(null);
    setSharedSnapshot(null);
    setCredentialStatus(null);
    setProviderRuntime(null);
    if(e instanceof V2Error && /SESSION|IDENTITY|CONTRACT|SCOPE/.test(e.code)){
      clearModelSetup(expiredWeb);
      if (expiredWeb || replacedWeb) {
        const {scope, attempts} = hostAttempts.current;
        const pending = expiredWeb ? attempts.filter(attempt => attempt.operation === "PROVIDER_CONFIGURATION") : [];
        hostAttempts.current = {scope: expiredWeb ? scope : "", attempts: pending};
        storeHostAttempts(hostAttempts.current.scope, pending);
        setHostRecovery(pending.map(attempt => ({...attempt, checking:false})));
        sessionVersion.current++;
        client.current.clear();
        current.current = null;
        previousRun.current = "";
        writePending.current = false;
        setBusy(false);
        setBootstrap(null);
        setBrowsing(false);
        setNotice("");
        setError(replacedWeb ? reasons.SESSION_REPLACED
          : pending.length ? "会话已撤销或更新，请重新连接。已提交的模型配置可核验原回执。"
          : expiredModelSetupDraft.current ? "会话已过期。请用原连接重新登录，再继续本页未提交的模型草稿。"
          : reasons.SESSION_REVOKED);
      } else clearHostAttempts();
      setRuntimeRestart(undefined);
      runtimeBudgetAttempt.current=undefined;
    }
  }, [clearQueuedInputs,clearModelSetup,clearHostAttempts]);
  const accept = useCallback((b: Envelope) => {
    if (current.current && !sameChatReceiptBinding(current.current, b))
      setTurns(turns => turns.filter(turn => !isUnsettledLocalReceipt(turn)));
    if (current.current?.session_generation !== b.session_generation || current.current?.owner_epoch !== b.owner_epoch)
      setNotificationInbox(null);
    const roles = object(b.data).roles;
    if (Array.isArray(roles)) {
      if (roles.includes("HOST_ADMIN")) {
        const scope = hostAttemptScope(b);
        if (hostAttempts.current.scope !== scope) {
          const attempts = readHostAttempts(scope);
          hostAttempts.current = {scope, attempts};
          storeHostAttempts(scope, attempts);
          setHostRecovery(attempts.map(attempt => ({...attempt, checking:false})));
        }
      } else clearHostAttempts();
    }
    if (current.current?.capabilities.shared_life_retention === true && b.capabilities.shared_life_retention !== true) {
      setRememberDraft(false);
      setRememberConnection(false);
    }
    if (previousRun.current && (previousRun.current !== b.run_generation || current.current?.privacy_scope.join(",") !== b.privacy_scope.join(","))) {
      setSnapshot(null);
      setTurns([]);
      setReceipt(null);
      setBackupStatus(null);
      setBiliSnapshot(null);
      setNotificationInbox(null);
      setSharedSnapshot(null);
      setCredentialStatus(null);
      setProviderRuntime(null);
      clearModelSetup();
      setDraft("");
      setPersonalDraft(false);
      setRememberDraft(false);
      setRememberConnection(false);
      bodyGeneration.current++;
    clearQueuedInputs();
    }
    previousRun.current = b.run_generation;
    current.current = b;
    setBootstrap(b);
  }, [clearQueuedInputs,clearModelSetup,clearHostAttempts]);
  const acceptPrivacy = useCallback((data: Record<string, unknown>) => {
    const watermark = data.privacy_watermark;
    if (typeof watermark !== "string") return;
    if (privacy.current && privacy.current !== watermark) {
      setTurns([]);
      setDraft("");
      setPersonalDraft(false);
      setRememberDraft(false);
      setRememberConnection(false);
      setReceipt(null);
      setBiliSnapshot(null);
      setNotificationInbox(null);
      setSharedSnapshot(null);
      clearModelSetup();
      bodyGeneration.current++;
    clearQueuedInputs();
    }
    privacy.current = watermark;
  }, [clearQueuedInputs,clearModelSetup]);
  const refresh = useCallback(async () => {
    const seq = ++readVersion.current;
    const version = sessionVersion.current;
    const pageVersion = routeVersion.current;
    const requestedPage = pageName.current;
    const started = performance.now();
    let memoryViewBinding: Envelope | undefined;
    try {
      const b = await client.current.bootstrap();
      if (
        version !== sessionVersion.current ||
        seq !== readVersion.current ||
        pageVersion !== routeVersion.current
      )
        return;
      accept(b);
      if (requestedPage === "memories") memoryViewBinding = b;
      const view = await client.current.view(sourcePage(requestedPage));
      memoryViewBinding = undefined;
      if (
        version !== sessionVersion.current ||
        seq !== readVersion.current ||
        pageVersion !== routeVersion.current
      )
        return;
      const viewData = object(view.data);
      acceptPrivacy(viewData);
      const roles = object(b.data).roles;
      const canConverse = Array.isArray(roles) && roles.includes("CONVERSATION");
      if (!canConverse) {
        setTurns([]);
        setDraft("");
        setPersonalDraft(false);
        setRememberDraft(false);
        setRememberConnection(false);
        bodyGeneration.current++;
    clearQueuedInputs();
      }
      // A reachable gateway still serves views while the chat owner is stopped.
      const hostCanServeHistory = object(b.data.host).process_ready !== false;
      if (requestedPage === "chat" && canConverse && hostCanServeHistory && b.capabilities.conversation_history === true) {
        const history = await client.current.conversationHistory();
        if (version !== sessionVersion.current || pageVersion !== routeVersion.current || seq !== readVersion.current) return;
        acceptPrivacy(object(history.data));
        setTurns(current => mergeRetainedTurns([...retainedTurns(history.data), ...pendingReceiptTurns(history.data)], current));
      } else if (requestedPage === "chat") {
        setTurns(current => current.filter(turn => !turn.restored));
      }
      if ((requestedPage === "home" || requestedPage === "room") && b.capabilities.shared_life_candidates === true) {
        const candidates = await client.current.sharedLifeCandidates();
        if (version !== sessionVersion.current || pageVersion !== routeVersion.current || seq !== readVersion.current) return;
        acceptPrivacy(object(candidates.data));
        setSharedSnapshot(candidates.data);
      } else setSharedSnapshot(null);
      if (requestedPage === "bilibili" && b.capabilities.platform_bilibili_history === true) {
        const readings = await client.current.bilibiliHistory();
        if (version !== sessionVersion.current || pageVersion !== routeVersion.current || seq !== readVersion.current) return;
        setBiliSnapshot(readings.data);
      } else setBiliSnapshot(null);
      if (requestedPage === "notifications" && canConverse && b.capabilities.notification_inbox === true) {
        const inbox = await client.current.notificationInbox().catch(() => null);
        if (version !== sessionVersion.current || pageVersion !== routeVersion.current || seq !== readVersion.current) return;
        if (inbox && inbox.owner_epoch === b.owner_epoch && inbox.run_generation === b.run_generation &&
          inbox.session_generation === b.session_generation && inbox.privacy_scope.join(",") === b.privacy_scope.join(",") &&
          typeof inbox.data.privacy_watermark === "string") {
          acceptPrivacy(inbox.data);
          setNotificationInbox(inbox.data);
        } else setNotificationInbox(null);
      } else setNotificationInbox(null);
      if (requestedPage === "models" && b.capabilities.durable_provider_binding === true
        && Array.isArray(object(b.data).roles) && (object(b.data).roles as unknown[]).includes("HOST_ADMIN")) {
        const credentials = await client.current.providerCredentials().catch(error => {
          // A transient credential read cannot invalidate the saved settings projection.
          if (!isConnectionReadFailure(error)) throw error;
          return null;
        });
        if (version !== sessionVersion.current || pageVersion !== routeVersion.current || seq !== readVersion.current) return;
        setCredentialStatus(credentials?.data ?? null);
      } else setCredentialStatus(null);
      if (requestedPage === "models" && b.capabilities.provider_runtime_configuration === true
        && Array.isArray(object(b.data).roles) && (object(b.data).roles as unknown[]).includes("HOST_ADMIN")) {
        const runtime=await client.current.providerRuntime();
        if(version!==sessionVersion.current || pageVersion!==routeVersion.current || seq!==readVersion.current)return;
        setProviderRuntime(runtime.data);
      } else setProviderRuntime(null);
      if (requestedPage === "backup" && b.capabilities.backup_status === true) {
        const backup = await client.current.backupStatus();
        if (
          version !== sessionVersion.current ||
          pageVersion !== routeVersion.current ||
          seq !== readVersion.current
        )
          return;
        setBackupStatus(object(backup.data));
      } else setBackupStatus(null);
      if (typeof viewData.privacy_watermark === "string" && viewData.privacy_watermark !== privacy.current) {
        // A newer auxiliary projection cannot make the older page current.
        setSnapshot(null);
        setLatency(Math.round(performance.now() - started));
        setError("");
        return;
      }
      const expiredDraft = expiredModelSetupDraft.current;
      if (expiredDraft) {
        expiredModelSetupDraft.current = null;
        if (view.coverage === "CURRENT" && sameChatReceiptBinding(expiredDraft.binding, view) &&
            viewData.privacy_watermark === expiredDraft.watermark &&
            Array.isArray(roles) && roles.includes("HOST_ADMIN") &&
            b.capabilities.provider_configuration_write === true) {
          editedModelSetupDraft.current = expiredDraft.draft;
          setModelSetupDraft(expiredDraft.draft);
          setModelSetupStatus("已恢复本页未提交的模型草稿。请检查后手动保存。");
        }
      }
      current.current = view;
      setSnapshot(view);
      setLatency(Math.round(performance.now() - started));
      setError("");
      return b;
    } catch (e) {
      if (
        version === sessionVersion.current &&
        seq === readVersion.current &&
        pageVersion === routeVersion.current
      ) {
        if (memoryViewBinding && isConnectionReadFailure(e)) {
          setSnapshot(null);
          setUnverifiedMemoryBinding(memoryViewBinding);
          setError("");
          return;
        }
        fail(e, isConnectionReadFailure(e));
        throw e;
      }
    }
  }, [page, accept, acceptPrivacy, fail, clearQueuedInputs]);
  useEffect(() => {
    const hash = () => {
      const next = route();
      if (next !== pageName.current) {
        pageName.current = next;
        routeVersion.current++;
        setPage(next);
        setSnapshot(null);
        setBackupStatus(null);
        setBiliSnapshot(null);
        setNotificationInbox(null);
        setSharedSnapshot(null);
        setCredentialStatus(null);
        setProviderRuntime(null);
        setPairOffer("");
        setNotice("");
      }
    };
    window.addEventListener("hashchange", hash);
    return () => window.removeEventListener("hashchange", hash);
  }, []);
  useEffect(() => {
    if (!bootstrap) return;
    let active = true;
    const poll = () => {
      if (active && !document.hidden && !writePending.current && !chatResumeRunning.current)
        void refresh().catch(() => {});
    };
    // Explicit navigation must still load Manager/read views during a chat.
    // Only periodic background refresh yields to the pending write.
    void refresh().catch(() => {});
    const timer = setInterval(poll, 10000);
    const resume = () => {
      if (!active || document.hidden) return;
      if (pageName.current === "chat") setChatResumeRequested(true);
      else poll();
    };
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [Boolean(bootstrap), refresh]);
  useEffect(() => {
    if (!isNative()) {
      let active = true;
      void client.current
        .bootstrap()
        .then((b) => {
          if (active) accept(b);
        })
        .catch(() => {});
      return () => {
        active = false;
      };
    }
    const open = () => {
      void nativePort.launchRoute().then(({ page }) => {
        if (livePages.includes(page)) {
          location.hash = page;
        }
      });
    };
    open();
    window.addEventListener("nana-native-route", open);
    void nativePort
      .status()
      .then(async (s) => {
        if (s.paired) {
          setIdentity(s.subject_id || "");
          const b = await client.current.bootstrap();
          accept(b);
        }
      })
      .catch(fail);
    return () => window.removeEventListener("nana-native-route", open);
  }, [accept, fail]);
  useEffect(() => {
    setStyleDraft([]);
    setSettingsSearch("");
    setDevices([]);
    setPairOffer("");
    offerVersion.current++;
    setOfferBusy(false);
    setOfferBusy(false);
  }, [page]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 6500);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    if (!nav) return;
    const aside = navRef.current;
    const previous = document.activeElement as HTMLElement | null;
    aside?.querySelector<HTMLButtonElement>("button")?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setNav(false);
      }
      if (e.key === "Tab" && aside) {
        const entries = Array.from(
          aside.querySelectorAll<HTMLElement>("button:not(:disabled),a[href],input:not(:disabled)"),
        );
        const first = entries[0],
          last = entries.at(-1);
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    const back = () => setNav(false);
    window.addEventListener("nana-android-back", back);
    document.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("nana-android-back", back);
      document.removeEventListener("keydown", key);
      (previous || navButton.current)?.focus();
    };
  }, [nav]);
  useEffect(() => {
    const viewport = window.visualViewport;
    let previousHeight = viewport?.height || innerHeight;
    const update = () => {
      const height = viewport?.height || innerHeight;
      const shrank = height < previousHeight;
      previousHeight = height;
      document.documentElement.toggleAttribute("data-nana-short-viewport", height < 600);
      document.documentElement.style.setProperty("--v3-viewport", `${height}px`);

      // A resized WebView can keep focus while leaving the model field beneath its keyboard.
      if (!shrank || height >= 600 || pageName.current !== "models" || !matchMedia("(max-width: 700px)").matches) return;
      const field = document.activeElement;
      if (!(field instanceof HTMLInputElement) || !field.closest(".next-setup")) return;
      const top = viewport?.offsetTop ?? 0;
      const nav = field.closest(".v3-space")?.querySelector(".v3-bottom-nav")?.getBoundingClientRect();
      const bottom = nav?.height && nav.top > top ? Math.min(top + height, nav.top) : top + height;
      const bounds = field.getBoundingClientRect();
      if (bounds.top < top || bounds.bottom > bottom) {
        window.scrollBy({ top: (bounds.top + bounds.bottom - top - bottom) / 2, behavior: "instant" });
      }
    };
    update();
    window.addEventListener("resize", update);
    viewport?.addEventListener("resize", update);
    return () => {
      window.removeEventListener("resize", update);
      viewport?.removeEventListener("resize", update);
      document.documentElement.style.removeProperty("--v3-viewport");
      document.documentElement.removeAttribute("data-nana-short-viewport");
    };
  }, []);
  const login = async () => {
    if (busy) return;
    setError("");
    const subject = identity.trim();
    if ((!isNative() || usePairCode) && (!subject || subject.length > 96)) {
      setError("请填写已有主体的 Subject ID（最多 96 个字符）。");
      return;
    }
    const address = base.trim(),
      pairingCode = code.trim(),
      name = deviceName.trim();
    if (isNative()) {
      try {
        const url = new URL(address);
        if (
          url.protocol !== "https:" ||
          !url.hostname ||
          url.username ||
          url.password ||
          url.search ||
          url.hash ||
          url.pathname !== "/" ||
          address.includes("\\") ||
          address.length > 256 ||
          url.port === "0"
        )
          throw new Error();
      } catch {
        setError(reasons.HTTPS_ORIGIN_REQUIRED);
        return;
      }
      if (!name || name.length > 64) {
        setError("请填写手机名称（最多 64 个字符）。");
        return;
      }
      if (usePairCode && (pairingCode.length < 24 || pairingCode.length > 128)) {
        setError(
          "请粘贴完整的一次性设备配对码（24–128 个字符），不是短数字码、登录口令或 Provider API Key。",
        );
        return;
      }
    } else if (password.length < 12) {
      setError("请输入宿主提供的完整会话口令（至少 12 个字符）。");
      return;
    }
    clearModelSetup(!isNative());
    setBusy(true);
    const version = sessionVersion.current;
    try {
      const b = isNative()
        ? usePairCode ? await client.current.pair(address, pairingCode, subject, name) : await client.current.loginDevice(address, name)
        : await client.current.login(password, subject);
      if (version === sessionVersion.current) {
        accept(b);
        if (isNative()) go("chat");
      }
    } catch (e) {
      fail(e, false, explain(e, usePairCode ? undefined : "password-login"));
    } finally {
      setPassword("");
      setCode("");
      if (version === sessionVersion.current) setBusy(false);
    }
  };
  const fresh = async () => {
    const version = sessionVersion.current;
    const b = await client.current.bootstrap();
    if (version !== sessionVersion.current)
      throw new V2Error("SESSION_REVOKED");
    accept(b);
    return b;
  };
  const updateTurn = useCallback((id: string, r: Envelope) => {
    const d = object(r.data);
    setTurns((xs) =>
      sequenceReceiptTurns(id,d,xs) ?? messageReceiptTurns(id,d,xs),
    );
    setReceipt(d);
  }, []);
  const cancelQueuedInput = (id: string) => {
    if (!chatInputs.current.some(item => item.id === id)) return;
    chatInputs.current = chatInputs.current.filter(item => item.id !== id);
    setWaitingInputs(chatInputs.current.length);
    setTurns(xs => xs.filter(turn => turn.id !== id));
  };
  const continueChat = () => {
    const active = activeChat.current, item = chatInputs.current[0];
    if (!active || !active.admitted || active.claimed || active.stopped || !item
        || chatDrain.current !== active.owner || item.retain || active.item.retain
        || item.privacyClass !== active.item.privacyClass || item.version !== active.item.version
        || item.bodyVersion !== active.item.bodyVersion || performance.now() >= item.expiresAt) return;
    active.claimed = true;
    chatInputs.current.shift(); setWaitingInputs(chatInputs.current.length);
    setTurns(xs => xs.map(t => t.id === item.id ? {...t,state:"REQUESTED",requestedAt:performance.now()}
      : t.id === active.item.id ? {...t,provisional:undefined} : t));
    const currentInput = () => item.version === sessionVersion.current && item.bodyVersion === bodyGeneration.current
      && chatDrain.current === active.owner;
    active.pending = (async () => {
      let dispatched = false;
      try {
        const b = await fresh();
        if (!currentInput()) return;
        if (performance.now() >= item.expiresAt) {
          setTurns(xs => xs.map(t => t.id === item.id ? {id:t.id,input:"",state:"LOCAL_EXPIRED"} : t));return;
        }
        if (!b.privacy_scope.includes(item.privacyClass)) throw new V2Error("SCOPE_DENIED");
        const request: MessageRequest = {...writeBase(b,item.id),text:item.input,topic:"daily",thread_id:"nana-space",
          privacy_class:item.privacyClass,require_model:active.requireModel,retain_shared_life:false,
          continuation_of:active.item.id};
        dispatched = true;
        const result = await client.current.write("message",request);
        if (!currentInput()) return;
        updateTurn(item.id,result);
        if (object(result.data).state !== "VERIFIED") {active.stopped=true;clearQueuedInputs(true);}
      } catch (e) {
        if (!currentInput()) return;
        if (e instanceof V2Error && ["CONTINUATION_WINDOW_CLOSED","REVISION_CONFLICT"].includes(e.code)) {
          // These exact server errors precede reservation/dispatch. Keep the
          // original ID and consent; no UNKNOWN request is automatically retried.
          chatInputs.current.unshift(item);setWaitingInputs(chatInputs.current.length);
          setTurns(xs => xs.map(t => t.id === item.id ? {...t,state:"WAITING_LOCAL"} : t));
          return;
        }
        active.stopped=true;
        if (e instanceof V2Error && /SESSION|IDENTITY|CONTRACT|SCOPE/.test(e.code)) {fail(e);return;}
        setError(explain(e));clearQueuedInputs(true);
        setTurns(xs => xs.map(t => t.id === item.id ? {id:t.id,input:"",state:dispatched?"UNKNOWN":"REJECTED"} : t));
      }
    })();
  };
  const send = async (retain = false, privacyClass: "PROJECT" | "PERSONAL" = "PROJECT") => {
    if (!draft.trim() || ((busy || writePending.current) && !chatDrain.current) || chatInputs.current.length >= 4) return;
    const owner = chatDrain.current || {};
    const queued = {id: crypto.randomUUID(), input: draft.trim(), retain, privacyClass,
      version: sessionVersion.current, bodyVersion: bodyGeneration.current, draftVersion: ++draftVersion.current,
      expiresAt: performance.now() + 20 * 60_000};
    chatInputs.current.push(queued);
    setWaitingInputs(chatInputs.current.length);
    setDraft(""); setPersonalDraft(false); setRememberDraft(false);
    setTurns(xs => [...xs.slice(-31), {id: queued.id, input: queued.input, state: "WAITING_LOCAL"}]);
    if (chatDrain.current) {continueChat();return;}
    chatDrain.current = owner; writePending.current = true; setBusy(true);
    try {
      while (chatDrain.current === owner && chatInputs.current.length) {
        const item = chatInputs.current.shift()!;
        setWaitingInputs(chatInputs.current.length);
        const {id, input, retain, privacyClass, version, bodyVersion} = item;
        if (version !== sessionVersion.current || bodyVersion !== bodyGeneration.current) break;
        if (performance.now() >= item.expiresAt) {
          setTurns(xs => xs.map(turn => turn.id === id ? {id, input: "", state: "LOCAL_EXPIRED"} : turn));
          continue;
        }
        let dispatched = false;
        let active: ActiveChat | null = null;
        let inFlight=[item],receiptId=id;
        setTurns(xs => xs.map(turn => turn.id === id ? {...turn, state: "REQUESTED", requestedAt: performance.now()} : turn));
        try {
          // Rebind before any dispatch; grouping consumes only already waiting
          // compatible bodies, with no batching timer or future-message promise.
          const b = await fresh();
          if (version !== sessionVersion.current || bodyVersion !== bodyGeneration.current) break;
          if (!b.privacy_scope.includes(privacyClass)) throw new V2Error("SCOPE_DENIED");
          if (retain && b.capabilities.shared_life_retention !== true) throw new V2Error("RETENTION_UNAVAILABLE");
          if(performance.now()>=item.expiresAt){
            setTurns(xs=>xs.map(t=>t.id===id?{id,input:"",state:"LOCAL_EXPIRED"}:t));continue;
          }
          if (object(b.data.host).process_ready === false) {
            const currentRoles = b.data.roles;
            if (!Array.isArray(currentRoles) || !currentRoles.includes("CONVERSATION"))
              throw new V2Error("SCOPE_DENIED");
            if (item.draftVersion === draftVersion.current) {
              setDraft(input);
              setPersonalDraft(privacyClass === "PERSONAL");
              setRememberDraft(retain);
            }
            clearQueuedInputs(true);
            setTurns(xs => xs.filter(turn => turn.id !== id));
            break;
          }
          if(b.capabilities.conversation_sequence===true && !retain){
            while(chatInputs.current.length && inFlight.length<4){
              const next=chatInputs.current[0];
              if(performance.now()>=next.expiresAt){
                chatInputs.current.shift();
                setTurns(xs=>xs.map(t=>t.id===next.id?{id:t.id,input:"",state:"LOCAL_EXPIRED"}:t));continue;
              }
              if(next.version!==version || next.bodyVersion!==bodyVersion || next.retain || next.privacyClass!==privacyClass
                || sequenceTextWireBytes([...inFlight.map(m=>m.input),next.input])>12288)break;
              inFlight.push(chatInputs.current.shift()!);
            }
          }
          setWaitingInputs(chatInputs.current.length);
          const grouped=inFlight.length>1;
          receiptId=inFlight.at(-1)!.id;
          if(grouped)setTurns(xs=>xs.map(t=>inFlight.some(m=>m.id===t.id)
            ? {...t,state:"REQUESTED",receiptId,requestedAt:performance.now()}:t));
          const request = {
            ...writeBase(b, receiptId), topic: "daily", thread_id: "nana-space", privacy_class: privacyClass,
            ...(b.capabilities.provider_readiness === true ? {require_model: true} : {}),
            ...(b.capabilities.shared_life_retention === true ? {retain_shared_life: retain} : {}),
          };
          const canContinue = !grouped && !retain && b.capabilities.conversation_continuation === true;
          if (canContinue) {
            active={owner,item,admitted:false,claimed:false,stopped:false,pending:null,
              requireModel:b.capabilities.provider_readiness===true};
            activeChat.current=active;
          }
          dispatched = true;
          const result = grouped
            ? await client.current.write("message.sequence",{...request,messages:inFlight.map(m=>({client_message_id:m.id,text:m.input}))})
            : b.capabilities.chat_streaming === true && (prefs.streamReplies || canContinue)
            ? await client.current.streamMessage({...request,text:input}, progress => {
                if (version === sessionVersion.current && bodyVersion === bodyGeneration.current) {
                  if (active) active.admitted=true;
                  setTurns(xs => xs.map(turn => turn.id === id ? {...turn, phase: progress.state,
                    ...(prefs.streamReplies && !active?.claimed && progress.text !== undefined ? {provisional: progress.text} : {})} : turn));
                  continueChat();
                }
              })
            : await client.current.write("message", {...request,text:input});
          if (version !== sessionVersion.current || bodyVersion !== bodyGeneration.current) break;
          updateTurn(receiptId, result);
          if (active) {active.admitted=false;await active.pending;}
          if (active?.stopped) break;
          const receipt = object(result.data);
          if (!grouped && item.draftVersion === draftVersion.current &&
            version === sessionVersion.current && bodyVersion === bodyGeneration.current &&
            result.owner_epoch === b.owner_epoch && result.run_generation === b.run_generation &&
            result.session_generation === b.session_generation && result.privacy_scope.includes(privacyClass) &&
            isUndispatchedModelRejection(receipt, receiptId)) {
            setDraft(input);
            setPersonalDraft(privacyClass === "PERSONAL");
            setNotice("模型准备未通过。草稿已放回输入框，可在检查模型后手动发送。");
          }
          // An uncertain/rejected original receipt never drains more waiting
          // bodies automatically. Only explicitly new input may start later.
          if (receipt.state !== "VERIFIED") { clearQueuedInputs(); break; }
          await refresh().catch(() => {});
        } catch (e) {
          if (active) {active.admitted=false;await active.pending;}
          if (version !== sessionVersion.current || bodyVersion !== bodyGeneration.current) break;
          if (e instanceof V2Error && /SESSION|IDENTITY|CONTRACT|SCOPE/.test(e.code)) {fail(e);break;}
          if (!dispatched && isConnectionReadFailure(e) && item.draftVersion === draftVersion.current) {
            setDraft(input);
            setPersonalDraft(privacyClass === "PERSONAL");
            setError("暂时无法连接宿主，未发送的草稿已恢复。");
            clearQueuedInputs(true);
            setTurns(xs => xs.filter(turn => turn.id !== id));
            break;
          }
          setError(explain(e));clearQueuedInputs(true);
          setTurns(xs=>xs.map(t=>inFlight.some(m=>m.id===t.id)
            ? {id:t.id,input:"",state:!dispatched?"REJECTED":t.id===receiptId?"UNKNOWN":"GROUP_PENDING",
              ...(inFlight.length>1?{receiptId}:{} )} : t));
          if (dispatched && e instanceof V2Error && ["UNKNOWN_VERIFY_ONLY", "STREAM_INTERRUPTED_VERIFY_ONLY",
              "INVALID_STREAM", "STREAM_RESPONSE_BOUND", "STREAM_FRAME_BOUND"].includes(e.code))
            await refresh().catch(() => {});
          break;
        } finally {
          if (activeChat.current === active) activeChat.current=null;
        }
      }
    } finally {
      if (chatDrain.current === owner) {
        chatDrain.current = null; writePending.current = false; setBusy(false);
      }
    }
  };
  const verify = useCallback(async (id: string, automatic = false) => {
    const pending = chatReceiptReads.current;
    const original = current.current;
    if (pending.has(id) || !original) return;
    const version = sessionVersion.current,
      bodyVersion = bodyGeneration.current;
    const stillCurrent = () => version === sessionVersion.current && bodyVersion === bodyGeneration.current;
    pending.add(id);
    if (!automatic) setNotice("");
    try {
      const result = await client.current.receipt(id);
      if (!stillCurrent()) return;
      const shown = current.current;
      if (!shown || !sameChatReceiptBinding(original, shown) || !sameChatReceiptBinding(shown, result)) {
        if (!automatic) await refresh().catch(() => {});
        return;
      }
      const receipt = object(result.data);
      if (receipt.receipt_id !== id || (automatic && receipt.operation !== "MESSAGE" && receipt.operation !== "MESSAGE_SEQUENCE")) {
        if (!automatic) setNotice("宿主未返回这条消息的原回执，请稍后重试。");
        return;
      }
      if (!isTerminalReceipt(receipt.state)) {
        if (!automatic) setNotice("原回执还没有最终结果，可稍后再次核验。");
        return;
      }
      updateTurn(id, result);
    } catch (e) {
      if (!stillCurrent()) return;
      if (automatic) {
        if (e instanceof V2Error && /SESSION|IDENTITY|CONTRACT|SCOPE/.test(e.code)) fail(e);
      } else if (isConnectionReadFailure(e)) setNotice("暂时无法核验这条回执，请在连接恢复后重试。");
      else if (e instanceof V2Error && e.code === "RECEIPT_NOT_FOUND")
        setNotice("宿主暂时没有这条回执，请稍后核验原请求。");
      else fail(e);
    } finally {
      pending.delete(id);
    }
  }, [fail, refresh, updateTurn]);
  useEffect(() => {
    if (!chatResumeRequested || busy || document.hidden) return;
    setChatResumeRequested(false);
    const original = current.current;
    if (!original || pageName.current !== "chat" || chatResumeRunning.current) return;
    const version = sessionVersion.current;
    const bodyVersion = bodyGeneration.current;
    const pageVersion = routeVersion.current;
    const ids = new Set(turns.filter(isUnsettledLocalReceipt).map(turn => turn.receiptId || turn.id));
    const stillHere = () => version === sessionVersion.current && bodyVersion === bodyGeneration.current &&
      pageVersion === routeVersion.current && !document.hidden && current.current &&
      sameChatReceiptBinding(original, current.current);
    chatResumeRunning.current = true;
    void refresh().then(async session => {
      if (!session || !sameChatReceiptBinding(original, session)) return;
      for (const id of ids) {
        if (!stillHere()) break;
        await verify(id, true);
      }
    }).catch(() => {}).finally(() => { chatResumeRunning.current = false; });
  }, [busy, chatResumeRequested, refresh, turns, verify]);
  const command = async (
    operation: CommandRequest["operation"],
    target?: string,
  ) => {
    const priority = ["PAUSE", "BUSY", "AVAILABLE", "REVOKE"].includes(operation);
    if ((busy && !priority) || priorityPending.current) return;
    if (priority) { priorityPending.current=true; setPriorityBusy(true); }
    else setBusy(true);
    const version = sessionVersion.current;
    if (operation === "WITHDRAW") {
      setTurns([]);
      setSnapshot(null);
    }
    try {
      const b = await fresh();
      const r = await client.current.write("command", {
        ...writeBase(b),
        operation,
        ...(target ? { target_id: target } : {}),
      });
      if (version !== sessionVersion.current) return;
      setReceipt(object(r.data));
      await refresh();
    } catch (e) {
      if (version === sessionVersion.current) fail(e);
    } finally {
      if (priority) { priorityPending.current=false; setPriorityBusy(false); }
      else if (version === sessionVersion.current) setBusy(false);
    }
  };
  const saveLanguageFeedback=async(turn:Turn,choice:FeedbackChoice)=>{
    if(writePending.current || !turn.exchangeId || !turn.reply)throw new V2Error("REQUEST_BUSY");
    const id=crypto.randomUUID(),version=sessionVersion.current;
    let dispatched=false;
    writePending.current=true;setBusy(true);
    try{
      const b=await fresh();
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      if(typeof choice!=="string" && b.capabilities.memory_use_feedback!==true)throw new V2Error("CAPABILITY_UNAVAILABLE");
      if(!reviewableResponse(turn.reply,b.capabilities.long_reply_feedback===true))throw new V2Error("CAPABILITY_UNAVAILABLE");
      const sample=languageFeedbackSample(turn,id,choice,Math.floor(Date.now()*1000));
      const responseBinding=await languageFeedbackResponseBinding(turn.reply);
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      dispatched=true;
      const response=await client.current.write("conversation.feedback",{...writeBase(b,id),consent:true,
        exchange_record_id:turn.exchangeId,sample,...responseBinding});
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      const result=object(response.data);setReceipt(result);
      return {id,state:String(result.state)};
    }catch(error){
      if(version!==sessionVersion.current)throw error;
      const state=noteFailureState(error,dispatched);
      setReceipt({receipt_id:id,state,operation:"LANGUAGE_FEEDBACK"});
      return {id,state};
    }finally{writePending.current=false;if(version===sessionVersion.current)setBusy(false);}
  };
  const verifyLanguageFeedback=async(id:string)=>{
    const version=sessionVersion.current;
    const response=await client.current.receipt(id);
    if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
    const result=object(response.data);setReceipt(result);
    return {id,state:String(result.state)};
  };
  const saveMemoryNote=async(text:string,privacy_class:"PUBLIC"|"PROJECT"|"PERSONAL",target_id?:string)=>{
    if(writePending.current)throw new V2Error("REQUEST_BUSY");
    const id=crypto.randomUUID(),version=sessionVersion.current;
    let dispatched=false;
    writePending.current=true;setBusy(true);
    try{
      const b=await fresh();
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      if(!b.privacy_scope.includes(privacy_class))throw new V2Error("SCOPE_DENIED");
      dispatched=true;
      const response=await client.current.write("memories.note",{...writeBase(b,id),text,privacy_class,consent:true,...(target_id?{target_id}:{})});
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      const receipt=object(response.data);setReceipt(receipt);
      setNotice(receipt.state==="VERIFIED"?"备注已保存；它是你提供的声明，不会冒充主体亲历。":typeof receipt.error==="string"?(reasons[receipt.error]||"保存结果待核验，请查看原回执。"):"保存结果待核验，不会重复提交。");
      await refresh();
      return {id,state:String(receipt.state)};
    }catch(error){
      if(version===sessionVersion.current){
        const state=noteFailureState(error,dispatched);
        setReceipt({receipt_id:id,state,operation:"MEMORY_NOTE",dispatch_happened:state==="REJECTED"?false:"UNKNOWN"});
        setNotice(explain(error));
        return {id,state};
      }
      throw error;
    }finally{writePending.current=false;if(version===sessionVersion.current)setBusy(false);}
  };
  const verifyMemoryNote=async(id:string)=>{
    const version=sessionVersion.current;
    const response=await client.current.receipt(id);
    if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
    const receipt=object(response.data);setReceipt(receipt);await refresh();
    return {id,state:String(receipt.state)};
  };
  const host = async (operation: HostControl, releaseId?: string) => {
    const release = releaseId ? { release_id: releaseId } : {};
    const prompt = releaseId
      ? `确认${hostControlLabels[operation]}到 ${releaseId}？原主体将短暂停机，结果以宿主回执为准。`
      : `确认请求云端 ${operation}？这不会创建新主体；最终状态以服务端核验为准。`;
    if (
      (busy && operation !== "STOP") || priorityPending.current ||
      !window.confirm(prompt)
    )
      return;
    const priority = operation === "STOP";
    if (priority) clearQueuedInputs();
    if (priority) { priorityPending.current=true; setPriorityBusy(true); }
    else setBusy(true);
    const version = sessionVersion.current;
    const id = crypto.randomUUID();
    let scope = "";
    let submitted = false;
    try {
      const b = await fresh();
      scope = hostAttempts.current.scope;
      if (!scope) return;
      if (releaseId && object(b.data.host).release_id === releaseId) {
        setNotice("目标版本已经是当前版本。");
        await refresh();
        return;
      }
      setHostConfirming(count => count + 1);
      const confirmation = await client.current.confirm({
        operation,
        expected_revision: b.revision,
        ...release,
      }).finally(() => setHostConfirming(count => count - 1));
      if (version !== sessionVersion.current || scope !== hostAttempts.current.scope) return;
      updateHostAttempts(id, operation, releaseId);
      markHostRecovery(id, {progress:"SUBMITTING"});
      submitted = true;
      const r = await client.current.write("host.operation", {
        ...writeBase(b, id),
        operation,
        ...release,
        confirmation_id: confirmation,
      });
      if (version !== sessionVersion.current || scope !== hostAttempts.current.scope) return;
      const value = object(r.data);
      if(value.receipt_id!==id || value.operation!==operation || typeof value.dispatch_happened!=="boolean")
        throw new V2Error("UNKNOWN_VERIFY_ONLY");
      if (releaseId && value.state === "VERIFIED" && object(value.result).release_id !== releaseId)
        throw new V2Error("UNKNOWN_VERIFY_ONLY");
      if (isTerminalReceipt(value.state)) updateHostAttempts(id);
      else {
        const progress = hostReceiptProgress(value.state);
        if (!progress) throw new V2Error("UNKNOWN_VERIFY_ONLY");
        markHostRecovery(id, {progress, dispatched:value.dispatch_happened});
      }
      setReceipt(value);
      await refresh().catch(() => {});
    } catch (e) {
      if (version !== sessionVersion.current || (scope && scope !== hostAttempts.current.scope)) return;
      if(submitted && (!(e instanceof V2Error) || !/SESSION|IDENTITY|CONTRACT|SCOPE|STALE_RUN_NO_REPLAY/.test(e.code))){
        markHostRecovery(id, {progress:"UNKNOWN", dispatched:undefined});
        setNotice("宿主操作的结果待确认，请核验原请求编号。");
      } else {
        if (submitted) updateHostAttempts(id);
        fail(e);
      }
    } finally {
      if (priority) { priorityPending.current=false; setPriorityBusy(false); }
      else if (version === sessionVersion.current) setBusy(false);
    }
  };
  const verifyHostRecovery = async (entry: HostRecovery) => {
    if(entry.checking)return;
    const version=sessionVersion.current;
    const scope = hostAttempts.current.scope;
    markHostRecovery(entry.id, {checking:true, error:undefined});
    try {
      const response = await client.current.receipt(entry.id);
      const value=object(response.data);
      if (version !== sessionVersion.current || scope !== hostAttempts.current.scope) return;
      if(scope!==hostAttemptScope(response) || value.receipt_id!==entry.id || value.operation!==entry.operation || typeof value.dispatch_happened!=="boolean")
        throw new V2Error("RESULT_UNVERIFIED");
      const reportedRelease = object(value.result).release_id;
      if (entry.releaseId && value.state === "VERIFIED" && reportedRelease !== undefined && reportedRelease !== entry.releaseId)
        throw new V2Error("RESULT_UNVERIFIED");
      if(!isTerminalReceipt(value.state)){
        const progress = hostReceiptProgress(value.state);
        if (!progress) throw new V2Error("RESULT_UNVERIFIED");
        markHostRecovery(entry.id, {checking:false, progress, dispatched:value.dispatch_happened});
        return;
      }
      updateHostAttempts(entry.id);
      setReceipt(value);
      if (entry.operation === "PROVIDER_RUNTIME_CONFIGURATION" && entry.budget) {
        const restart = runtimeRestartFromReceipt(response, {...entry.budget, id:entry.id});
        if (restart) setRuntimeRestart(restart);
      }
      if (entry.operation === "PROVIDER_CONFIGURATION" || entry.operation === "PROVIDER_RUNTIME_CONFIGURATION")
        await refresh().catch(() => {});
    }catch(error){
      if (version !== sessionVersion.current || scope !== hostAttempts.current.scope) return;
      if(error instanceof V2Error && /SESSION|IDENTITY|CONTRACT|SCOPE/.test(error.code))fail(error);
      else markHostRecovery(entry.id, {checking:false, error:"暂时无法读取原回执，请稍后再次核验。"});
    }
  };
  const bindProvider = async (providerId: string, revision: number) => {
    if (busy) return;
    const version = sessionVersion.current;
    setBusy(true);
    try {
      const b = await fresh();
      const credentials = b.capabilities.durable_provider_binding === true ? await client.current.providerCredentials() : null;
      if (version !== sessionVersion.current) return;
      const vault = vaultMetadata(credentials?.data);
      if (b.capabilities.durable_provider_binding === true && !vault) throw new V2Error("PROVIDER_VAULT_REVISION_REQUIRED");
      if (credentials && pageName.current === "models") setCredentialStatus(credentials.data);
      const r = await client.current.bindProviderCredential({
        ...writeBase(b), provider_profile_id: providerId, profile_revision: revision,
        ...(vault ? {expected_vault_revision: vault.revision} : {}),
      }, b.capabilities.durable_provider_binding === true);
      if (version !== sessionVersion.current) return;
      const result = object(r.data);
      if (!["BOUND_IN_HOST_MEMORY", "BOUND_IN_HOST_VAULT"].includes(String(result.state))) throw new V2Error("SECRET_BINDING_UNCONFIRMED");
      setNotice(result.state === "BOUND_IN_HOST_VAULT"
        ? "凭据已保存在宿主加密保险库，服务重启可恢复。请通过已有管理入口确认应用；没有调用模型或增加付费授权。"
        : "凭据仅绑定到服务器内存。请在管理页确认重启以应用；服务器重启后需要重新绑定。此操作没有调用模型。");
      await refresh();
    } catch (e) {
      if (version === sessionVersion.current) {
        setNotice(explain(e));
        await refresh().catch(() => {});
      }
    } finally {
      if (version === sessionVersion.current) setBusy(false);
    }
  };
  const revokeProvider = async (providerId: string, revision: number) => {
    if (busy || !window.confirm("撤销这个供应商的凭据并暂停其后续调用？已经发出的请求不会重放或被当作取消。")) return;
    const version = sessionVersion.current;
    setBusy(true);
    try {
      const b = await fresh();
      const credentials = await client.current.providerCredentials();
      if (version !== sessionVersion.current) return;
      const vault = vaultMetadata(credentials.data);
      if (!vault) throw new V2Error("PROVIDER_VAULT_REVISION_REQUIRED");
      if (pageName.current === "models") setCredentialStatus(credentials.data);
      const r = await client.current.revokeProviderCredential({
        ...writeBase(b), provider_profile_id: providerId, profile_revision: revision,
        ...(vault ? {expected_vault_revision: vault.revision} : {}),
      });
      if (version !== sessionVersion.current) return;
      const result = object(r.data);
      if (!["REVOKED", "CREDENTIAL_REVOKED", "REVOKED_AND_PROVIDER_DISABLED", "REVOKED_PROVIDER_DISABLED"].includes(String(result.state))) throw new V2Error("SECRET_REVOCATION_UNCONFIRMED");
      const affected = Array.isArray(result.disabled_provider_profile_ids) ? result.disabled_provider_profile_ids.length : 1;
      setNotice(`凭据已撤销，共暂停 ${affected} 个共用此凭据的供应商。已有请求仍以原回执为准；请通过管理入口明确重启以应用。`);
      await refresh();
    } catch (e) {
      if (version === sessionVersion.current) {
        setNotice(explain(e));
        await refresh().catch(() => {});
      }
    } finally {
      if (version === sessionVersion.current) setBusy(false);
    }
  };
  const writeProviderCommand = async (b: Envelope, id: ReturnType<typeof crypto.randomUUID>, command: ProviderCommand) => {
    const scope = hostAttempts.current.scope;
    updateHostAttempts(id, "PROVIDER_CONFIGURATION");
    const response = await client.current.write("providers.command", {...writeBase(b, id), command});
    const result = object(response.data);
    if (scope === hostAttempts.current.scope && result.receipt_id === id && isTerminalReceipt(result.state))
      updateHostAttempts(id);
    return response;
  };
  const applyProvider = async (command: ProviderCommand, checkedProviderId?: string) => {
    if (busy || writePending.current) throw new V2Error("REQUEST_BUSY");
    const id = crypto.randomUUID(),
      version = sessionVersion.current;
    let sent=false;
    let blockedReason: string | undefined;
    writePending.current=true;
    setBusy(true);
    try {
      const b = await fresh();
      if(checkedProviderId!==undefined){
        if(command.operation!=="SET_CAPABILITY_ROUTE" || command.route?.operation!=="COGNITION" ||
           b.capabilities.provider_candidate_readiness!==true)
          throw new V2Error("PROVIDER_CANDIDATE_READINESS_UNAVAILABLE");
        const state=await client.current.providerCandidateReadiness(
          checkedProviderId,command.route.primary_model_profile_id,command.expected_revision);
        if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
        if(state!=="READY_LOCAL_GATES"){
          blockedReason=readinessLabel(state);
          throw new V2Error(state);
        }
      }
      sent=true;
      const r = await writeProviderCommand(b, id, command);
      if (version !== sessionVersion.current)
        throw new V2Error("SESSION_REVOKED");
      const d = object(r.data);
      if(d.receipt_id!==id)throw new V2Error("UNKNOWN_VERIFY_ONLY");
      setReceipt(d);
      if (d.state !== "VERIFIED")
        throw new V2Error(
          typeof d.error === "string" ? d.error : "UNKNOWN_VERIFY_ONLY",
        );
      const result = object(d.result);
      setNotice(
        `云端配置已保存 · revision ${String(result.configuration_revision)}；不代表模型调用授权或实时生效。`,
      );
      await refresh();
    } catch (e) {
      if (version === sessionVersion.current) {
        if (!sent) {
          const reason = blockedReason ?? explain(e);
          setNotice(reason);
          if (checkedProviderId !== undefined) return {blockedReason: reason};
          throw e;
        }
        const code = e instanceof V2Error ? e.code : "UNKNOWN_VERIFY_ONLY";
        if (code === "UNKNOWN_VERIFY_ONLY")
          setReceipt({
            receipt_id: id,
            state: "UNKNOWN",
            dispatch_happened: "UNKNOWN",
            error: code,
          });
        setNotice(
          code === "PROVIDER_CONFIG_REVISION_CONFLICT"
            ? "配置版本已变化，请刷新后重新选择；旧请求不会自动重发。"
            : code === "UNKNOWN_VERIFY_ONLY"
              ? "模型配置结果待确认。请在「待核验宿主操作」查询原回执，避免重复提交。"
              : code,
        );
      }
      throw e;
    } finally {
      if (version === sessionVersion.current){writePending.current=false;setBusy(false);}
    }
  };
  const readSetupCatalog = async (progress: ModelSetupProgress, revision: number, current: () => void, afterId?: string) => {
    const response=await client.current.providerModels(progress.pid,revision,afterId);
    current();
    const data=object(response.data);
    if(data.provider_profile_id!==progress.pid || data.profile_revision!==revision)
      throw new V2Error("PROVIDER_CONFIG_REVISION_CONFLICT");
    let catalog;
    try {catalog=readModelCatalog(data);} catch {throw new V2Error("PROVIDER_CATALOG_FORMAT");}
    noteCatalogCooldown(catalog.retryAfterMs);
    return catalog;
  };
  const chooseSetupCatalog = async (
    progress: ModelSetupProgress, revision: number, current: () => void, setStatus: (s:string) => void,
    afterId?: string,
  ) => {
    if(afterId===undefined){progress.catalog=undefined;setModelSetupCatalog(undefined);}
    try {
      const page=await readSetupCatalog(progress,revision,current,afterId);
      const catalog=mergeModelCatalog(progress.catalog,page,revision,afterId);
      setModelSetupHostBlocked(false);
      progress.catalog=catalog;setModelSetupCatalog(catalog);
      setStatus(!catalog.models.length ? "目录未列出模型，可以手动填写。"
        : catalog.truncated ? "已读取部分模型。可选择列表中的模型，或手动填写。"
        : "目录连接成功。请选择模型，也可手动填写。");
    } catch(error) {
      current();
      if(error instanceof V2Error)noteCatalogCooldown(error.retryAfterMs);
      const code=error instanceof V2Error ? error.code : undefined;
      setModelSetupHostBlocked(code==="PROVIDER_HOST_NOT_AUTHORIZED");
      if(code==="PROVIDER_HOST_NOT_AUTHORIZED" || code==="PROVIDER_CATALOG_AUTH" || code==="PROVIDER_CONFIG_REVISION_CONFLICT"){
        progress.catalog=undefined;setModelSetupCatalog(undefined);
      }
      const message=error instanceof Error && !(error instanceof V2Error) ? error.message : explain(error);
      setStatus(message+(progress.catalog ? " 已读取的模型仍可选，也可手动填写。" : " 可手动填写并保存，当前默认模型保持不变。"));
    }
  };
  const setupModel = async (draft: ProviderDraft, setStatus: (s: string) => void) => {
    const version=sessionVersion.current;
    if(busy || writePending.current || modelSetupPending.current===version)return;
    const existing=modelSetupProgress.current;
    const approvedRevision=modelSetupPhase==="REVIEW_MODEL" ? existing?.approvedPreflightRevision : undefined;
    if(modelSetupPhase==="CHOOSE_MODEL"){
      if(!existing?.nativeSetup || existing.step!==1 || !existing.credentialBound)return;
      const selected={...existing.draft,modelId:draft.modelId.trim()};
      try {modelCommand(selected,existing.pid,existing.mid,0);}
      catch(error){setStatus(explain(error));return;}
      existing.draft=selected;
      existing.modelSelected=true;
      existing.activateAfterSave=existing.catalog?.models.includes(selected.modelId)===true;
    }
    if(!modelSetupProgress.current){
      const suffix=crypto.randomUUID().replaceAll("-", "").slice(0,16);
      const pid="provider.next-"+suffix,mid="model.next-"+suffix;
      const nativeSetup=isNative() && bootstrap?.capabilities.native_secret_binding===true;
      try {
        providerCommand(draft,pid,0);
        if(!nativeSetup)modelCommand(draft,pid,mid,0);
      } catch(error) {
        setStatus(error instanceof Error ? error.message : explain(error));
        return;
      }
      modelSetupProgress.current={draft:{...draft},suffix,pid,mid,step:0,
        credentialBound:false,bindingUncertain:false,nativeSetup,
        checkBeforeActivation:typeof bootstrap?.capabilities.provider_candidate_readiness === "boolean"};
    }
    modelSetupPending.current=version;writePending.current=true;setBusy(true);
    const progress=modelSetupProgress.current;
    const currentStep=()=>{
      if(version!==sessionVersion.current || modelSetupProgress.current!==progress)
        throw new V2Error("SESSION_REVOKED");
    };
    const reviewChangedRoute = async () => {
      progress.approvedPreflightRevision=undefined;
      setModelSetupCandidateReady(false);
      setModelSetupPhase("REVIEW_MODEL");
      setStatus("宿主配置已更新，本次未切换默认模型。请核对上方已保存的默认模型，再重新预检。系统不会自动重试。");
      await refresh().catch(()=>{});
    };
    setModelSetupPhase(progress.pendingId?"VERIFY":"RESUME");
    try {
      if(progress.bindingUncertain){
        setStatus("正在核验宿主当前凭据状态，不会再次提交密钥…");
        const settings=readProviderSettings((await client.current.view("settings")).data.provider_settings);currentStep();
        const credentials=await client.current.providerCredentials();currentStep();
        if(settings.state!=="CURRENT" || settings.revision===undefined || progress.providerRevision===undefined ||
           !hasCurrentProviderCredential(credentials.data,progress.pid,progress.providerRevision,settings.revision))
          throw new V2Error("SECRET_BINDING_UNCONFIRMED");
        // This confirms only an existing credential, not the lost bind request or key validity.
        progress.credentialBound=true;progress.bindingUncertain=false;progress.credentialRecovered=true;
      }
      while(progress.step<3){
        currentStep();
        if(progress.pendingId){
          setStatus("核验原请求；不会重复提交已派发步骤…");
          const pending=progress.pendingId;
          const response=await client.current.receipt(pending);currentStep();
          if(response.data.receipt_id!==pending)throw new V2Error("RESULT_UNVERIFIED");
          setReceipt(object(response.data));
          if (isTerminalReceipt(response.data.state)) updateHostAttempts(pending);
          if(response.data.state==="REJECTED"){
            progress.pendingId=undefined;
            throw new V2Error(typeof response.data.error==="string"?response.data.error:"REQUEST_REJECTED");
          }
          if(response.data.state!=="VERIFIED")throw new V2Error("UNKNOWN_VERIFY_ONLY");
          progress.pendingId=undefined;progress.step++;continue;
        }
        const b=await fresh();currentStep();
        const settings=readProviderSettings((await client.current.view("settings")).data.provider_settings);currentStep();
        if(settings.state!=="CURRENT" || settings.revision===undefined)throw new V2Error("CONFIGURATION_UNAVAILABLE");
        if(approvedRevision!==undefined && settings.revision!==approvedRevision){
          await reviewChangedRoute();
          return;
        }
        const {pid,mid,suffix}=progress;
        const profile=settings.providers.find(p=>p.id===pid);
        if(progress.step>0){
          const expected=providerCommand(progress.draft,pid,settings.revision).provider!;
          if(!profile || !profile.enabled || profile.baseUrl!==expected.base_url || profile.protocol!==expected.protocol
            || profile.name!==expected.display_name || profile.timeoutMs!==expected.default_timeout_ms
            || (progress.providerRevision!==undefined && profile.revision!==progress.providerRevision))
            throw new V2Error("PROVIDER_SETUP_CHANGED");
          progress.providerRevision=profile.revision;
        }
        if(progress.step===1 && progress.nativeSetup && !progress.modelSelected){
          if(!isNative() || b.capabilities.native_secret_binding!==true || profile?.revision===undefined)
            throw new V2Error("CAPABILITY_UNAVAILABLE");
          if(!progress.credentialBound){
            const credentials=b.capabilities.durable_provider_binding===true?await client.current.providerCredentials():null;currentStep();
            const vault=vaultMetadata(credentials?.data);
            if(b.capabilities.durable_provider_binding===true && !vault)throw new V2Error("PROVIDER_VAULT_REVISION_REQUIRED");
            setStatus("请在手机安全输入框中输入 API Key…");
            progress.bindingUncertain=true;
            try {
              const result=object((await client.current.bindProviderCredential({
                ...writeBase(b),provider_profile_id:pid,profile_revision:profile.revision,
                ...(vault?{expected_vault_revision:vault.revision}:{}),
              },b.capabilities.durable_provider_binding===true)).data);currentStep();
              if(!["BOUND_IN_HOST_MEMORY","BOUND_IN_HOST_VAULT"].includes(String(result.state)))throw new V2Error("SECRET_BINDING_UNCONFIRMED");
              progress.credentialBound=true;progress.bindingUncertain=false;
            } catch(e){
              if(e instanceof Error && e.message==="SECRET_INPUT_CANCELLED")progress.bindingUncertain=false;
              throw e;
            }
          }
          setModelSetupPhase("CHOOSE_MODEL");
          if(b.capabilities.provider_model_discovery===true && Date.now()>=catalogReadAfter){
            setStatus("正在读取服务商目录…");
            await chooseSetupCatalog(progress,profile.revision,currentStep,setStatus);
          }else{
            setStatus("宿主凭据已就绪。可以手动填写模型名称，当前默认模型保持不变。");
          }
          await refresh();return;
        }
        if(progress.step===2){
          const model=settings.models.find(m=>m.id===mid);
          if(!model || !model.enabled || model.providerId!==pid || model.remoteModel!==progress.draft.modelId
            || model.operations.length!==1 || model.operations[0]!==progress.draft.operation
            || model.contextLimit!==progress.draft.contextLimit || model.outputLimit!==progress.draft.outputLimit)throw new V2Error("PROVIDER_SETUP_CHANGED");
          if(!progress.activateAfterSave || !progress.credentialBound || b.capabilities.native_secret_binding!==true){
            progress.step=3;setModelSetupPhase("SAVED");
            setStatus(progress.nativeSetup
              ? "供应商与模型已保存。当前默认模型保持不变。"
              : "供应商与模型已保存。请使用已授权手机绑定凭据，再手动选择默认模型；当前路由未变。");
            await refresh();return;
          }
          const preflight = b.capabilities.provider_candidate_readiness;
          if (progress.checkBeforeActivation || typeof preflight === "boolean") {
            progress.checkBeforeActivation=true;
            progress.approvedPreflightRevision=undefined;
            setModelSetupCandidateReady(false);
            if (preflight !== true) {
              setModelSetupPhase("REVIEW_MODEL");
              setStatus("同一主体的 Core 暂未提供候选预检。候选已保存，当前默认模型保持不变。");
              return;
            }
            setStatus("正在查看候选模型的授权和预算…");
            try {
              const state=await client.current.providerCandidateReadiness(pid,mid,settings.revision);
              currentStep();
              if(state==="READY_LOCAL_GATES"){
                const latestView=await client.current.view("settings");currentStep();
                const latest=readProviderSettings(latestView.data.provider_settings);
                // NO_DATA can describe an empty settings feed with a current provider projection.
                if(!sameChatReceiptBinding(b,latestView) ||
                   (latestView.coverage!=="CURRENT" && latestView.coverage!=="NO_DATA") ||
                   latest.state!=="CURRENT" || latest.revision!==settings.revision){
                  setModelSetupPhase("REVIEW_MODEL");
                  setStatus("这次预检结果已失效。请核对当前宿主配置后重新预检。本次没有提交默认模型切换。");
                  return;
                }
                if(approvedRevision!==settings.revision){
                  progress.approvedPreflightRevision=settings.revision;
                  setModelSetupCandidateReady(true);
                  setModelSetupPhase("REVIEW_MODEL");
                  setStatus("本地授权与预算已核对。可设为默认模型，真实生成仍待确认。");
                  return;
                }
              }else{
                setModelSetupPhase("REVIEW_MODEL");
                setStatus(readinessLabel(state)+"。候选已保存，当前默认模型保持不变。");
                return;
              }
            }catch(error){
              currentStep();
              setModelSetupPhase("REVIEW_MODEL");
              setStatus(explain(error)+" 候选已保存，当前默认模型保持不变。");
              return;
            }
          }
        }
        const step=progress.step;
        const currentRoute=settings.routes.find(route=>route.operation==="COGNITION");
        setStatus(["保存供应商…","保存模型…","凭据已绑定，设置默认对话模型…"][step]);
        const command=step===0?providerCommand(progress.draft,pid,settings.revision)
          :step===1?modelCommand(progress.draft,pid,mid,settings.revision)
          :routeCommand("COGNITION",mid,currentRoute?.fallbacks.filter(id=>id!==mid)??[],settings.revision,currentRoute);
        if(command.provider)command.provider.secret_ref="next."+suffix;
        const id=crypto.randomUUID();
        progress.submitted=true;
        progress.pendingId=id;
        const response=await writeProviderCommand(b,id,command);currentStep();
        setReceipt(object(response.data));
        if(response.data.receipt_id!==id)throw new V2Error("RESULT_UNVERIFIED");
        if(response.data.state==="REJECTED")progress.pendingId=undefined;
        if(response.data.state!=="VERIFIED")throw new V2Error(
          typeof response.data.error==="string"?response.data.error:response.data.state==="UNKNOWN"?"UNKNOWN_VERIFY_ONLY":"REQUEST_REJECTED");
        progress.pendingId=undefined;progress.step++;
      }
      setModelSetupPhase("SAVED");
      setStatus(progress.credentialRecovered
        ? "已使用宿主当前凭据保存模型和路由；原绑定回执及密钥正确性仍未确认。配置可能需要重启才能生效。"
        : "凭据已绑定，模型和路由已保存。实际可用性以服务器状态为准；配置可能需要重启才能生效。");
      await refresh();
    }catch(e){
      if(version!==sessionVersion.current || modelSetupProgress.current!==progress)return;
      if(progress.step===2 && e instanceof V2Error &&
         (e.code==="REVISION_CONFLICT" || e.code==="PROVIDER_CONFIG_REVISION_CONFLICT")){
        // The gateway can refuse a stale revision before reserving a receipt.
        if(progress.pendingId){
          updateHostAttempts(progress.pendingId);
          progress.pendingId=undefined;
        }
        await reviewChangedRoute();
        return;
      }
      setModelSetupPhase(progress.bindingUncertain?"BINDING_UNKNOWN":progress.pendingId?"VERIFY":"RESUME");
      if(progress.pendingId)setReceipt({receipt_id:progress.pendingId,state:"UNKNOWN",dispatch_happened:"UNKNOWN"});
      if(progress.bindingUncertain){
        setStatus("绑定回执未确认。可核验并使用宿主当前凭据继续；不会重发密钥，凭据正确性仍需实际验证。");
      }else if(progress.step===1 && progress.pendingId){
        setStatus("供应商已保存。模型保存结果待确认。请核验原回执，系统不会重复提交。尚未切换默认模型。");
      }else{
        setStatus(explain(e)+" 已核验步骤保留在当前连接；继续时使用原配置 ID，待确认步骤只核验原回执。");
      }
      await refresh().catch(()=>{});
    }finally{
      if(modelSetupPending.current===version)modelSetupPending.current=null;
      if(version===sessionVersion.current){setBusy(false);writePending.current=false;}
    }
  };
  const testSetupCatalog = async (setStatus: (s:string) => void, afterId?: string) => {
    const version=sessionVersion.current,progress=modelSetupProgress.current;
    const choosing=modelSetupPhase==="CHOOSE_MODEL";
    if(!progress || (progress.step!==3 && !(choosing && progress.step===1)) ||
       busy || writePending.current || catalogRequestPending.current || Date.now()<catalogReadAfter ||
       (afterId!==undefined && (!choosing || progress.catalog?.nextAfterId!==afterId)))return;
    writePending.current=true;setBusy(true);
    const current=()=>{
      if(version!==sessionVersion.current || modelSetupProgress.current!==progress)
        throw new V2Error("SESSION_REVOKED");
    };
    try {
      setStatus(afterId===undefined ? "正在读取服务商模型目录；不会生成回复…" : "正在读取下一页模型…");
      const bootstrap=await fresh();current();
      if(bootstrap.capabilities.provider_model_discovery!==true)throw new V2Error("CAPABILITY_UNAVAILABLE");
      const settings=readProviderSettings((await client.current.view("settings")).data.provider_settings);current();
      if(settings.state!=="CURRENT" || settings.revision===undefined)throw new V2Error("CONFIGURATION_UNAVAILABLE");
      const profile=settings.providers.find(p=>p.id===progress.pid);
      const expected=providerCommand(progress.draft,progress.pid,settings.revision).provider!;
      if(!profile || !profile.enabled || profile.revision===undefined || profile.baseUrl!==expected.base_url ||
         profile.protocol!==expected.protocol || profile.name!==expected.display_name ||
         profile.timeoutMs!==expected.default_timeout_ms ||
         (progress.providerRevision!==undefined && profile.revision!==progress.providerRevision))
        throw new V2Error("PROVIDER_SETUP_CHANGED");
      if(choosing){
        await chooseSetupCatalog(progress,profile.revision,current,setStatus,afterId);
        return;
      }
      const model=settings.models.find(m=>m.id===progress.mid);
      if(!model || !model.enabled || model.providerId!==progress.pid || model.remoteModel!==progress.draft.modelId ||
         model.operations.length!==1 || model.operations[0]!==progress.draft.operation ||
         model.contextLimit!==progress.draft.contextLimit || model.outputLimit!==progress.draft.outputLimit)
        throw new V2Error("PROVIDER_SETUP_CHANGED");
      const catalog=await readSetupCatalog(progress,profile.revision,current);
      setStatus(catalog.models.includes(progress.draft.modelId)
        ? "已读取服务商目录并找到所选模型；能否实际对话仍需使用时验证。"
        : catalog.truncated
          ? "已读取部分目录，尚未找到所选模型；可继续手动确认，实际对话仍需使用时验证。"
          : "已读取服务商目录，但未列出所选模型；请核对模型名称，实际可用性尚未验证。");
      return catalog.retryAfterMs;
    } catch(error) {
      if(version===sessionVersion.current){
        if(error instanceof V2Error)noteCatalogCooldown(error.retryAfterMs);
        if(modelSetupProgress.current===progress){
          if(choosing && error instanceof V2Error && error.code==="PROVIDER_SETUP_CHANGED"){
            progress.catalog=undefined;setModelSetupCatalog(undefined);
          }
          setStatus(explain(error));
        }
      }
    } finally {
      if(version===sessionVersion.current){writePending.current=false;setBusy(false);}
    }
  };
  const saveProviderRuntime = async (input: RuntimeBudgetInput) => {
    const version=sessionVersion.current;
    if (busy || writePending.current || runtimeBudgetPending.current===version) throw new V2Error("REQUEST_BUSY");
    runtimeBudgetPending.current=version;setBusy(true);
    setRuntimeRestart(undefined);
    runtimeBudgetAttempt.current=undefined;
    const id=crypto.randomUUID();
    try {
      const b=await fresh();
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      const budget={revision:input.configuration_revision+1,ownerEpoch:b.owner_epoch,run:b.run_generation,
        providerId:input.provider_profile_id,profileRevision:input.profile_revision};
      runtimeBudgetAttempt.current={id,...budget};
      updateHostAttempts(id, "PROVIDER_RUNTIME_CONFIGURATION", undefined, budget);
      const response=await client.current.write("providers.runtime",{...writeBase(b,id),...input});
      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
      const result=object(response.data);
      if(result.receipt_id!==id)throw new V2Error("UNKNOWN_VERIFY_ONLY");
      if(isTerminalReceipt(result.state))updateHostAttempts(id);
      setReceipt(result);
      if(result.state!=="VERIFIED")throw new V2Error(typeof result.error==="string"?result.error:"UNKNOWN_VERIFY_ONLY");
      setRuntimeRestart(runtimeRestartFromReceipt(response,runtimeBudgetAttempt.current));
      setNotice("运行预算、连接与后台模型设置已保存。请明确重启以应用；重启前仍使用原设置，尚未因保存调用模型。");
      await refresh();
    } catch(error) {
      if(version===sessionVersion.current){
        if(error instanceof V2Error && error.code==="UNKNOWN_VERIFY_ONLY")setReceipt({receipt_id:id,state:"UNKNOWN",dispatch_happened:"UNKNOWN"});
        setNotice(explain(error));await refresh().catch(()=>{});
      }
      throw error;
    } finally {
      if(runtimeBudgetPending.current===version)runtimeBudgetPending.current=null;
      if(version===sessionVersion.current)setBusy(false);
    }
  };
  const verifyLatestReceipt = async () => {
    const id = text(receipt?.receipt_id),
      version = sessionVersion.current;
    if (!id || busy) return;
    try {
      const r = await client.current.receipt(id);
      if (version === sessionVersion.current) {
        const verified=object(r.data);
        if(verified.receipt_id!==id)throw new V2Error("RESULT_UNVERIFIED");
        if ((verified.operation === "PROVIDER_CONFIGURATION" || verified.operation === "PROVIDER_RUNTIME_CONFIGURATION")
          && isTerminalReceipt(verified.state))
          updateHostAttempts(id);
        setReceipt(current=>current?.receipt_id===id ? verified : current);
        const restart=runtimeRestartFromReceipt(r,runtimeBudgetAttempt.current);
        if(restart)setRuntimeRestart(restart);
        await refresh();
      }
    } catch (e) {
      if (version === sessionVersion.current) setNotice(explain(e));
    }
  };
  const logout = async () => {
    sessionVersion.current++;
    offerVersion.current++;
    bodyGeneration.current++;
    clearQueuedInputs();
    setBusy(true);
    const pending = client.current.logout();
    client.current.clear();
    setBootstrap(null);
    setSnapshot(null);
    setTurns([]);
    setDevices([]);
    setPairOffer("");
    setDraft("");
    setPersonalDraft(false);
    setRememberDraft(false);
    setRememberConnection(false);
    setReceipt(null);
    clearHostAttempts();
    setRuntimeRestart(undefined);
    runtimeBudgetAttempt.current=undefined;
    setBackupStatus(null);
    setBiliSnapshot(null);
    setNotificationInbox(null);
    setSharedSnapshot(null);
    setCredentialStatus(null);
    setProviderRuntime(null);
    clearModelSetup();
    setBrowsing(false);
    setStyleDraft([]);
    setNotice("");
    setError("");
    current.current = null;
    privacy.current = "";
    previousRun.current = "";
    try {
      await pending;
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };
  const listDevices = async () => {
    const version = sessionVersion.current,
      pv = routeVersion.current;
    try {
      const r = await client.current.devices();
      if (version === sessionVersion.current && pv === routeVersion.current)
        setDevices((object(r.data).devices as unknown[]).map(object));
    } catch (e) {
      if (version === sessionVersion.current) fail(e);
    }
  };
  const offer = async () => {
    if (offerBusy) return;
    const version = sessionVersion.current,
      pv = routeVersion.current,
      ov = ++offerVersion.current;
    setOfferBusy(true);
    setPairOffer("");
    try {
      const r = await client.current.offer(
        deviceName,
        [...(pairManagement
          ? ["READER", "CONVERSATION", "MANAGER", "HOST_ADMIN"]
          : ["READER", "CONVERSATION"]), ...(pairPrivate ? ["PRIVATE_CONTEXT"] : [])],
      );
      if (
        version === sessionVersion.current &&
        pv === routeVersion.current &&
        ov === offerVersion.current
      )
        setPairOffer(text(object(r.data).pairing_code));
    } catch (e) {
      if (version === sessionVersion.current) fail(e);
    } finally {
      if (ov === offerVersion.current) setOfferBusy(false);
    }
  };
  const revokeDevice = async (id: string) => {
    if (!window.confirm("撤销这台设备的会话权限？")) return;
    const version = sessionVersion.current;
    try {
      await client.current.revoke(id);
      if (version === sessionVersion.current) {
        setDevices([]);
        setNotice("服务端已接受设备撤销。");
      }
    } catch (e) {
      if (version === sessionVersion.current) fail(e);
    }
  };
  const roles =
    bootstrap && Array.isArray(object(bootstrap.data).roles)
      ? (object(bootstrap.data).roles as string[])
      : [];
  const manager = roles.includes("MANAGER"),
    admin = roles.includes("HOST_ADMIN");
  const data = snapshot ? object(snapshot.data) : {};
  const hostState = object(
    data.host || (bootstrap ? object(bootstrap.data).host : {}) || {},
  );
  const gatewayObservation = !bootstrap ? "DISCONNECTED" : error ? "UNKNOWN" : "REACHABLE";
  const observedHost = bootstrap && gatewayObservation === "REACHABLE" ? object(bootstrap.data.host) : undefined;
  const runtimeStatus = describeRuntime(observedHost);
  const items = Array.isArray(data.items) ? data.items.map(object) : [];
  const skillVersions = page === "growth" && !["UNKNOWN", "UNAVAILABLE", "STALE", "BLOCKED_SCOPE"].includes(snapshot?.coverage ?? "UNKNOWN") &&
    Array.isArray(data.skill_versions) ? data.skill_versions : undefined;
  const otherGrowthRecords = page === "growth"
    ? items.filter(item => item.section !== "learning" && (!skillVersions || item.section !== "skills"))
    : [];
  const memories = Array.isArray(data.memories)
    ? data.memories.map(object)
    : [];
  const healthy = Boolean(snapshot) && !error;
  const missingMemoryView = page === "memories" && !snapshot && !error && bootstrap === unverifiedMemoryBinding;
  const memoryProjectionIssue = missingMemoryView
    ? "已核对同一主体的连接，当前记忆尚未核实。请重新读取记忆。"
    : page === "memories" && snapshot ? memoryProjectionIssues[snapshot.coverage] : undefined;
  const memoryAvailable = healthy && !memoryProjectionIssue;
  const hostNotReady = observedHost?.process_ready === false;
  const hasConversationRole = roles.includes("CONVERSATION");
  const chatViewReady = healthy && object(data.host).process_ready !== false;
  const conversation = hasConversationRole && chatViewReady && !hostNotReady;
  const chatConnectionWait = bootstrap && hasConversationRole && !error && !conversation
    ? hostNotReady
      ? {label: `已登录 · ${runtimeStatus.label === "已停机" ? "主体已停机" : runtimeStatus.label}`,
        next: runtimeStatus.next}
      : {label: "已登录 · 正在读取会话", next: "可以先写草稿。若等待过久，可重新读取状态。"}
    : undefined;
  const providerData = bootstrap ? object(object(bootstrap.data).provider || {}) : {};
  const rawReadiness = providerData.readiness;
  const providerReadyCode = rawReadiness && typeof rawReadiness === "object" && !Array.isArray(rawReadiness) && typeof object(rawReadiness).state === "string" ? String(object(rawReadiness).state) : undefined;
  const lastChatTurn = page === "chat" ? turns.at(-1) : undefined;
  const lastModelRefusal = conversation && lastChatTurn?.state === "REJECTED" && receipt &&
    isUndispatchedModelRejection(receipt, lastChatTurn.id) ? lastChatTurn.error : undefined;
  const runtimeSettings=providerRuntime ? object(providerRuntime) : undefined;
  const restartForBudget=runtimeRestart && runtimeSettings?.can_configure===true && runtimeSettings.configuration_revision===runtimeRestart.revision &&
    bootstrap?.owner_epoch===runtimeRestart.ownerEpoch && bootstrap.run_generation===runtimeRestart.run &&
    Array.isArray(runtimeSettings.profiles) && runtimeSettings.profiles.some(profile => profile?.enabled === true &&
      profile.provider_profile_id === runtimeRestart.providerId && profile.profile_revision === runtimeRestart.profileRevision);
  const setupProviderId=modelSetupProgress.current?.pid;
  const pendingRecovery = hostRecovery.filter(entry => entry.id !== modelSetupProgress.current?.pendingId);
  const canRequestSetupAccess=admin && healthy && modelSetupHostBlocked &&
    bootstrap?.capabilities.provider_runtime_configuration===true && runtimeSettings?.can_configure===true &&
    setupProviderId && Array.isArray(runtimeSettings.profiles) &&
    runtimeSettings.profiles.some(profile=>profile?.provider_profile_id===setupProviderId);
  const focusSection = (id: string) => requestAnimationFrame(() => {
    const section=document.getElementById(id);
    section?.focus({preventScroll:true});
    section?.scrollIntoView({block:"start"});
  });
  const go = (p: Destination) => {
    if (p !== pageName.current) {
      pageName.current = p;
      routeVersion.current++;
    }
    location.hash = p;
    setPage(p);
    setNav(false);
    setNavigationSearch("");
    setSnapshot(null);
    setBackupStatus(null);
    setBiliSnapshot(null);
    setNotificationInbox(null);
    setSharedSnapshot(null);
    setCredentialStatus(null);
    setProviderRuntime(null);
    setPairOffer("");
    setNotice("");
    window.scrollTo({ top: 0, behavior: "instant" });
  };
  const notify = (message: string) => setNotice(message);
  const connected = Boolean(bootstrap);
  const themeButton = (
    <button
      className="v3-icon-button"
      aria-label="切换晨雾与月光"
      onClick={() =>
        setPrefs((p) => ({
          ...p,
          theme:
            document.documentElement.dataset.theme === "dark"
              ? "light"
              : "dark",
        }))
      }
    >
      {prefs.theme === "light" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
  const navLinks = navigationSpaces(navigationSearch).map(({ title, pages }) => (
    <div className="v3-nav-group" key={title}>
      <span>{title}</span>
      {pages.map((p) => {
        const Icon = v3Icons[p];
        return (
          <button
            key={p}
            className={p === page ? "selected" : ""}
            onClick={() => go(p)}
            aria-current={p === page ? "page" : undefined}
          >
            <Icon size={19} />
            <span>{destinations[p][0]}</span>
            {p === page && <i />}
          </button>
        );
      })}
    </div>
  ));
  const controls = (
    <div className="v3-actions" id={page==="runtime" ? "runtime-host-controls" : undefined} tabIndex={page==="runtime" ? -1 : undefined}>
      {immediateHostControls.map((op) => (
        <button
          key={op}
          className="v3-button soft"
          disabled={priorityBusy || (busy && op !== "STOP") || !admin || !healthy}
          onClick={() => void host(op)}
        >
          {hostControlLabels[op]}
        </button>
      ))}
    </div>
  );
  return (
    <div className="live-space v3-space">
      <a href="#v3-content" className="skip-link">
        跳到主要内容
      </a>
      {nav && (
        <button
          className="v3-nav-scrim"
          aria-label="关闭导航遮罩"
          onClick={() => setNav(false)}
        />
      )}
      <aside
        className={`live-nav v3-sidebar ${nav ? "open" : ""}`}
        aria-label={`${productName} 页面`}
        ref={navRef}
      >
        <button className="v3-brand" onClick={() => go("home")}>
          <span className="v3-brand-mark">✧</span>
          <span>
            <strong className="v3-brand-name" title={productName}>{productName}</strong><small>A LITTLE LIFE TOGETHER</small>
          </span>
        </button>
        <button
          className="v3-icon-button v3-nav-close"
          aria-label="关闭导航"
          onClick={() => setNav(false)}
        >
          <X size={20} />
        </button>
        <div className="v3-sidebar-companion">
          <SubjectAvatar size={50} enabled={prefs.avatar} />
          <span>
            <strong>生活的小宇宙</strong>
            <small>
              {connected ? "同一个主体，许多种相遇" : "等一个真实的连接"}
            </small>
          </span>
          <span
            className={`v3-dot ${runtimeStatus.ready ? "online" : ""}`}
          />
        </div>
        <label className="v3-search v3-destination-search">
          <Search size={16} aria-hidden="true" />
          <input type="search" aria-label="查找功能" placeholder="查找功能"
            value={navigationSearch} onChange={(event) => setNavigationSearch(event.target.value)} />
        </label>
        <nav aria-label="产品空间">
          {navLinks.length ? navLinks : <p className="v3-muted" role="status">没有匹配的功能</p>}
        </nav>
        <div className="v3-sidebar-bottom">
          <span>✦</span>
          <p>
            一起看世界，
            <br />
            也拥有自己的光。
          </p>
          <small>ONE SUBJECT · MANY WINDOWS</small>
        </div>
      </aside>
      <main
        className={`live-main v3-main ${page === "chat" && (connected || browsing) ? "v3-main-chat" : ""}`}
        id="v3-content"
        data-subject-id={bootstrap?.subject_id}
      >
        <header className="live-top v3-top">
          <div className="v3-top-title">
            <button
              className="v3-icon-button v3-mobile-menu"
              aria-label="打开导航"
              onClick={() => setNav(true)}
              ref={navButton}
            >
              <Menu size={22} />
            </button>
            <span className="v3-top-brand">
              {productName} <span>/</span>
            </span>
            <span>{destinations[page][0]}</span>
          </div>
          <div className="v3-top-tools">
            <span className="v3-connection-label">
              <span className={`v3-dot ${runtimeStatus.ready ? "online" : ""}`} />
              {connected
                ? runtimeStatus.ready
                  ? bootstrap?.realm === "PRODUCTION_SINGLE_SUBJECT"
                    ? "在线"
                    : "测试连接"
                  : runtimeStatus.label
                : "未连接"}
            </span>
            <button
              className="v3-icon-button"
              aria-label="打开通知信箱"
              onClick={() => go("notifications")}
            >
              <Bell size={18} />
            </button>
            {themeButton}
            {connected && (
              <button
                className="v3-icon-button"
                aria-label="退出并清除本机视图"
                title="退出并清除本机视图"
                onClick={() => void logout()}
              >
                <LogOut size={16} />
              </button>
            )}
            {connected && (
              <button
                className="v3-icon-button"
                aria-label="刷新真实状态"
                onClick={() => void refresh().catch(() => {})}
              >
                <RefreshCw size={17} />
              </button>
            )}
            <button
              className="v3-profile-button"
              aria-label="打开设置中心"
              onClick={() => go("settings")}
            >
              <SubjectAvatar size={31} enabled={prefs.avatar} />
            </button>
          </div>
        </header>
        {error && (
          <div className="v3-error" role="alert">
            <WifiOff size={17} />
            <span>{error}</span>
            {connected && (
              <button onClick={() => void refresh().catch(() => {})}>
                重新读取状态
              </button>
            )}
          </div>
        )}
        {connected && !snapshot && !error && !missingMemoryView && (page !== "chat" || !chatConnectionWait) && (
          <div
            className="v3-skeleton"
            role="status"
            aria-label="正在读取当前来源投影"
          >
            <span />
            <span />
            <span />
          </div>
        )}
        {!connected && !browsing ? (
          <section className="v3-welcome">
            <div className="v3-welcome-visual">
              <div className="v3-welcome-orbit" />
              <SubjectAvatar size={240} enabled={prefs.avatar} />
              <span className="v3-eyebrow">{productName} · V3</span>
              <h1>
                生活有了一个
                <br />
                <em>柔软的入口。</em>
              </h1>
              <p>
                持续的生活，独立的世界，
                <br />
                和我们慢慢积累的日常。
              </p>
              <div className="v3-inline">
                <span className="v3-chip">持续的主体</span>
                <span className="v3-chip">真实的记忆</span>
                <span className="v3-chip">自由地生长</span>
              </div>
            </div>
            <V3Card
              title={
                isNative() ? "把生活的窗口带在身边" : "欢迎回到这个小小空间"
              }
              eyebrow="A LITTLE CLOSER, EVERY DAY"
              className="v3-login-card"
            >
              <p>连接已有的云端主体。你的手机，是继续交流的一扇窗口。</p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void login();
                }}
              >
                {isNative() && (
                  <label>
                    服务器 HTTPS 地址
                    <input
                      aria-label="服务器 HTTPS 地址"
                      value={base}
                      onChange={(e) => setBase(e.target.value)}
                      placeholder="https://你的服务器"
                      inputMode="url"
                      autoCapitalize="none"
                      spellCheck={false}
                      autoComplete="off"
                    />
                  </label>
                )}
                {(!isNative() || usePairCode) && <label>
                  Subject ID
                  <input
                    aria-label="Subject ID"
                    value={identity}
                    onChange={(e) => setIdentity(e.target.value)}
                    maxLength={96}
                    autoComplete="off"
                    placeholder="已核验的主体 ID"
                  />
                </label>}
                {isNative() ? (
                  <>
                    <label>
                      手机名称
                      <input
                        aria-label="手机名称"
                        value={deviceName}
                        onChange={(e) => setDeviceName(e.target.value)}
                        maxLength={64}
                      />
                    </label>
                    {usePairCode && <label>
                      一次性配对码
                      <input
                        aria-label="一次性配对码"
                        type="password"
                        value={code}
                        onChange={(e) => setCode(e.target.value)}
                        maxLength={128}
                        autoCapitalize="none"
                        spellCheck={false}
                        autoComplete="off"
                        aria-describedby="pair-code-help"
                      />
                      <small id="pair-code-help">
                        请粘贴宿主生成的完整设备配对码，仅在手机本地使用。当前{" "}
                        {code.trim().length} 个字符。
                      </small>
                    </label>}
                    <button type="button" className="v3-button ghost" onClick={() => setUsePairCode(!usePairCode)}>{usePairCode ? "使用服务器口令登录" : "已有配对码？"}</button>
                  </>
                ) : (
                  <label>
                    会话口令
                    <input
                      aria-label="会话口令"
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      maxLength={128}
                      autoComplete="current-password"
                      placeholder="由可信宿主提供"
                    />
                  </label>
                )}
                <button
                  className="v3-button primary v3-full"
                  type="submit"
                  disabled={busy}
                >
                  {busy ? "正在核验身份…" : isNative() && !usePairCode ? "登录并连接" : "安全连接"}
                  <ArrowUpRight size={17} />
                </button>
              </form>
              <div className="v3-secure-note">
                <ShieldCheck size={17} />
                <span>
                  {isNative()
                    ? "配对凭据由原生 Keystore 保护，网页不可见。"
                    : "会话由 Secure / HttpOnly Cookie 保护。"}{" "}
                  不要输入 Provider API Key。
                </span>
              </div>
              <p className="v3-muted">{maintenanceEntryUnavailable}</p>
              <button
                className="v3-button ghost v3-full"
                onClick={() => setBrowsing(true)}
              >
                先看看空间 · 离线浏览 <ChevronRight size={15} />
              </button>
            </V3Card>
          </section>
        ) : (
          <>
            {!connected && (
              <div className="v3-offline-note">
                <Cloud size={16} />
                <span>离线浏览 · 所有生活记录留白，配置仅为本页草稿</span>
                <button
                  onClick={() => {
                    setBrowsing(false);
                    setDraft("");
                    setPersonalDraft(false);
                    setRememberDraft(false);
                    setRememberConnection(false);
                  }}
                >
                  连接已有主体
                </button>
              </div>
            )}
            {bootstrap && bootstrap.realm !== "PRODUCTION_SINGLE_SUBJECT" && (
              <div className="v3-dev-banner">
                <ShieldCheck size={13} />
                隔离开发实例 · 非生产环境
              </div>
            )}
            {page !== "home" && page !== "room" && page !== "chat" && (
              <section className="v3-page-heading">
                <span className="v3-eyebrow">
                  {page === "models"
                    ? "AI RESOURCES & CAPABILITY ROUTING"
                    : page === "memories"
                      ? "EVERY MEMORY HAS A SOURCE"
                      : "A CONTINUOUS LIFE, MANY WAYS TO CONNECT"}
                </span>
                <h1>
                  {destinations[page][0]}
                  <span> ✧</span>
                </h1>
                <p>
                  {v3Descriptions[page] ||
                    "来自同一个 Core 的真实记录，保留来源和边界。"}
                </p>
              </section>
            )}
            {(page === "home" || page === "room") && (
              <HomeView
                items={items}
                ready={healthy && Boolean(hostState.process_ready)}
                connected={connected}
                room={page === "room"}
                go={go}
                avatar={prefs.avatar}
                shares={healthy ? sharedCandidates(sharedSnapshot) : []}
              />
            )}
            {page === "chat" && (
              <ChatPane
                avatar={prefs.avatar}
                key={`${bootstrap?.run_generation || "offline"}:${bodyGeneration.current}`}
                turns={turns}
                onFeedback={manager && healthy && bootstrap?.capabilities.conversation_feedback===true ? saveLanguageFeedback : undefined}
                memoryFeedback={bootstrap?.capabilities.memory_use_feedback===true}
                longFeedback={bootstrap?.capabilities.long_reply_feedback===true}
                onVerifyFeedback={verifyLanguageFeedback}
                draft={draft}
                onDraft={editDraft}
                busy={busy}
                canQueue={chatDrain.current !== null && waitingInputs < 4}
                queuedCount={waitingInputs}
                cancelQueued={cancelQueuedInput}
                allowed={conversation}
                draftEditable={!connected || hasConversationRole}
                connectionWait={chatConnectionWait}
                refreshConnection={() => void refresh().catch(() => {})}
                send={(retain, privacyClass) => void send(retain, privacyClass)}
                readiness={providerReadyCode}
                lastModelRefusal={lastModelRefusal}
                streaming={prefs.streamReplies}
                onStreaming={bootstrap?.capabilities.chat_streaming === true ? next => setPrefs({...prefs,streamReplies:next}) : undefined}
                configure={() => go("models")}
                canRemember={bootstrap?.capabilities.shared_life_retention === true}
                canUsePersonal={bootstrap?.privacy_scope.includes("PERSONAL") === true}
                personal={personalDraft}
                onPersonal={setPersonalDraft}
                remember={rememberDraft || (rememberConnection && !personalDraft)}
                onRemember={(next) => {
                  setRememberDraft(next);
                  if (!next) setRememberConnection(false);
                }}
                rememberConnection={rememberConnection}
                onRememberConnection={(next) => {
                  setRememberConnection(next);
                  setRememberDraft(false);
                }}
                verify={(id) => void verify(turns.find(turn => turn.id === id)?.receiptId || id)}
                notice={notify}
              />
            )}
            {page === "memories" && (
              <MemoryCenter
                key={`${bootstrap?.run_generation || "offline"}:${privacy.current}`}
                memories={memories}
                projectionIssue={memoryProjectionIssue}
                onRefreshProjection={() => void refresh().catch(() => {})}
                onSearch={memoryAvailable && bootstrap?.capabilities.memory_search === true ? async (query) => {
                  const version = sessionVersion.current, watermark = privacy.current;
                  try {
                    const result = await client.current.searchMemories(query);
                    if (version !== sessionVersion.current) throw new V2Error("SESSION_REVOKED");
                    if (watermark !== privacy.current || object(result.data).privacy_watermark !== watermark) {
                      await refresh(); throw new V2Error("SOURCE_CHANGED_REFRESH_REQUIRED");
                    }
                    const rows = object(result.data).memories;
                    if (!Array.isArray(rows)) throw new V2Error("SOURCE_CHANGED_REFRESH_REQUIRED");
                    return rows.map(object);
                  } catch (error) { throw new Error(explain(error)); }
                } : undefined}
                onSaveNote={manager && memoryAvailable && bootstrap?.capabilities.memory_notes===true?saveMemoryNote:undefined}
                onVerifyNote={verifyMemoryNote}
                privacyScope={snapshot?.privacy_scope}
                available={memoryAvailable}
                busy={busy}
                canWithdraw={manager && memoryAvailable}
                onWithdraw={(id) => void command("WITHDRAW", id)}
                onNotice={notify}
              />
            )}
            {page === "models" && (
              <>{healthy && <ProviderRouteStatus settings={data.provider_settings} provider={providerData}/>}
                <ModelSetup catalog={modelSetupCatalog} catalogReadAfter={catalogReadAfter}
                catalogWaitSeconds={catalogWaitSeconds}
                disabled={busy || catalogReading || !admin || !healthy || bootstrap?.capabilities.provider_configuration_write !== true}
                canBindCredential={isNative() && bootstrap?.capabilities.native_secret_binding===true}
                savedCredentials={admin && isNative() && bootstrap?.capabilities.durable_provider_binding === true
                  ? {settings: data.provider_settings, status: credentialStatus} : undefined}
                key={modelSetupGeneration} phase={modelSetupPhase} draft={modelSetupDraft}
                onDraftChange={editModelSetupDraft}
                status={modelSetupStatus} onStatusChange={setModelSetupStatus}
                candidatePreflight={bootstrap?.capabilities.provider_candidate_readiness}
                candidateReady={modelSetupCandidateReady}
                onNew={() => clearModelSetup()} onSetup={setupModel}
                onTest={admin && healthy && bootstrap?.capabilities.provider_model_discovery===true ? testSetupCatalog : undefined}
                onRequestHostAccess={canRequestSetupAccess && setupProviderId ? () => {
                  setRuntimeSetupTarget(previous=>({id:setupProviderId,visit:(previous?.visit ?? 0)+1}));
                  focusSection("provider-runtime-settings");
                } : undefined}/>
                {admin && bootstrap?.capabilities.provider_runtime_configuration===true && runtimeSettings &&
                  <ProviderRuntimeSettings key={JSON.stringify([runtimeSettings.configuration_revision,runtimeSettings.profiles,runtimeSetupTarget?.visit])}
                    data={runtimeSettings} preferredProviderId={runtimeSetupTarget?.id}
                    onBackToSetup={runtimeSetupTarget ? () => focusSection("model-setup") : undefined}
                    restartRevision={restartForBudget ? runtimeRestart.revision : undefined}
                    onReviewRestart={() => {go("runtime");focusSection("runtime-host-controls");}}
                    disabled={busy || !healthy} onSave={saveProviderRuntime}/>}
                <ModelCenter
                key={`${bootstrap?.run_generation || "offline"}:${privacy.current}:${healthy}`}
                catalogReading={catalogReading}
                catalogReadAfter={catalogReadAfter}
                catalogWaitSeconds={catalogWaitSeconds}
                settings={data.provider_settings}
                available={healthy}
                onNotice={notify}
                canConfigure={
                  admin &&
                  healthy &&
                  bootstrap?.capabilities.provider_configuration_write === true
                }
                busy={busy}
                onApply={applyProvider}
                onCheckCandidate={admin && healthy && bootstrap?.capabilities.provider_candidate_readiness===true &&
                  bootstrap.capabilities.provider_configuration_write===true ? async (pid,mid,revision) => {
                    const version=sessionVersion.current;
                    try {
                      const state=await client.current.providerCandidateReadiness(pid,mid,revision);
                      if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
                      return state;
                    }catch(error){throw new Error(explain(error));}
                  } : undefined}
                credentialStatus={credentialStatus}
                onDiscover={admin && healthy && bootstrap?.capabilities.provider_model_discovery === true ? async (id, revision, afterId) => {
                  const version = sessionVersion.current;
                  if (catalogRequestPending.current || writePending.current) throw new Error("模型目录正在读取，请稍候。");
                  const requestToken = {};
                  catalogRequestPending.current = requestToken;
                  setCatalogReading(true);
                  try {
                    const result = await client.current.providerModels(id, revision, afterId);
                    if (version !== sessionVersion.current) throw new V2Error("SESSION_REVOKED");
                    const value = object(result.data);
                    if(value.provider_profile_id !== id || value.profile_revision !== revision)
                      throw new V2Error("PROVIDER_CONFIG_REVISION_CONFLICT");
                    const catalog = readModelCatalog(value);
                    noteCatalogCooldown(catalog.retryAfterMs);
                    return catalog;

                  } catch (error) {
                    if (version === sessionVersion.current && error instanceof V2Error)
                      noteCatalogCooldown(error.retryAfterMs);
                    throw new Error(explain(error));
                  }
                  finally {
                    if (catalogRequestPending.current === requestToken) {
                      catalogRequestPending.current = null; setCatalogReading(false);
                    }
                  }
                } : undefined}
                onRevokeCredential={admin && isNative() && bootstrap?.capabilities.durable_provider_binding === true ? revokeProvider : undefined}
                onBindCredential={admin && isNative() && bootstrap?.capabilities.native_secret_binding === true ? bindProvider : undefined}
              /></>
            )}
            {page === "bilibili" && <BilibiliView data={biliSnapshot} available={healthy && bootstrap?.capabilities.platform_bilibili_history === true}/>}
            {page === "backup" && (
              <BackupView
                key={`${sessionVersion.current}:${bootstrap?.session_generation}:${bootstrap?.owner_epoch}:${bootstrap?.run_generation}:${privacy.current}:${healthy}`}
                status={healthy ? backupStatus : null}
                recentReceipt={healthy && receipt?.operation === "BACKUP" ? receipt : null}
                canBackup={admin && healthy}
                busy={busy}
                backup={() => void host("BACKUP")}
                readReceipt={async id => {
                  const version = sessionVersion.current;
                  const original = current.current;
                  const response = await client.current.receipt(id);
                  if (version !== sessionVersion.current || !original || !current.current ||
                      !sameChatReceiptBinding(original, current.current) || !sameChatReceiptBinding(original, response))
                    throw new V2Error("SESSION_REVOKED");
                  return object(response.data);
                }}
              />
            )}
            {page === "notifications" && (
              <NotificationInbox data={healthy ? notificationInbox : null}
                supported={bootstrap?.capabilities.notification_inbox === true && roles.includes("CONVERSATION")}
                openHome={() => go("home")} />
            )}
            {["journal", "goals", "world", "growth"].includes(
              page,
            ) && (
              <div className="v3-stack">
                {page === "growth" ? (
                  <>
                    <LearningMethods items={items} coverage={error ? "UNKNOWN" : snapshot?.coverage} />
                    {otherGrowthRecords.length > 0 && (
                      <V3Card title="技能与经历"><RecordCards key="growth" items={otherGrowthRecords} /></V3Card>
                    )}
                  </>
                ) : (
                  <V3Card
                    title={page === "world" ? "正在留意的世界"
                      : page === "goals" ? "有自己的方向，也可以暂缓"
                      : "发生过，才写下来"}
                    eyebrow="SOURCED CORE PROJECTION"
                  >
                    <RecordCards key={page} items={items} />
                  </V3Card>
                )}
                {skillVersions && <SkillVersions versions={skillVersions} />}
                {page === "growth" && (
                  <div className="v3-notice">
                    <ShieldCheck size={19} />
                    <span>
                      技能资格和执行权限分开。安装新技能需后端流程；当前不在前端运行代码。bwrap
                      未资格的 Code Skills 保持不可用，其余原有能力不因此关闭。
                    </span>
                  </div>
                )}
                <button className="v3-button soft" onClick={() => go("chat")}>
                  <MessageCircle size={17} />
                  聊聊这个方向
                </button>
              </div>
            )}
            {page === "devices" && (
              <div className="v3-stack">
                <PlatformPanel client={client.current} canManage={roles.includes('HOST_ADMIN') && bootstrap?.capabilities.platform_configuration_write === true}/>
                <V3Card
                  title="同一段生活，许多入口"
                  eyebrow="ONE SUBJECT · MANY SURFACES"
                >
                  <div className="v3-device-grid">
                    {[
                      "这台手机",
                      "电脑 / 网页",
                      "QQ",
                      "哔哩哔哩",
                      "未来眼镜",
                    ].map((name, i) => (
                      <article key={name}>
                        <span className="v3-device-icon">
                          {i === 0 ? (
                            <Smartphone />
                          ) : i === 1 ? (
                            <Monitor />
                          ) : (
                            <Orbit />
                          )}
                        </span>
                        <h3>{name}</h3>
                        <small>
                          {i === 0 && isNative() && connected
                            ? "当前配对会话"
                            : i === 1 && connected && !isNative()
                              ? "当前网页会话"
                              : "未核验 / 未提供连接回执"}
                        </small>
                      </article>
                    ))}
                  </div>
                  <p className="v3-muted">
                    设备是入口，不拥有第二份长期记忆。这里不控制手机其他
                    App，也不自动接管 QQ / B站。
                  </p>
                  <div className="v3-tag-row">
                    {(Array.isArray(data.surfaces) ? data.surfaces : []).map(
                      (s, i) => {
                        const r = object(s);
                        return (
                          <span className="v3-chip" key={i}>
                            {text(r.platform)} · {text(r.state)}
                          </span>
                        );
                      },
                    )}
                  </div>
                </V3Card>
                <V3Card title="连接诊断">
                  <ConnectionView
                    runtime={runtimeStatus}
                    gateway={gatewayObservation}
                    roles={roles}
                  />
                  <div className="v3-inline">
                    <span className="v3-chip">
                      最近读取 {latency === null ? "尚未测量" : `${latency} ms`}
                    </span>
                    <button
                      className="v3-button soft"
                      disabled={!connected}
                      onClick={() => void refresh().catch(() => {})}
                    >
                      重新读取
                    </button>
                  </div>
                </V3Card>
                <V3Card title="配对与设备权限" eyebrow="EXPLICIT DEVICE GRANTS">
                  {admin && healthy ? (
                    <>
                      <button
                        className="v3-button soft"
                        onClick={() => void listDevices()}
                      >
                        查看已绑定设备
                      </button>
                      <label>
                        新设备名称
                        <input
                          value={deviceName}
                          onChange={(e) => {
                            setDeviceName(e.target.value);
                            setPairOffer("");
                            offerVersion.current++;
                            setOfferBusy(false);
                          }}
                          maxLength={64}
                        />
                      </label>
                      <label className="v3-check">
                        <input
                          type="checkbox"
                          checked={pairManagement}
                          onChange={(e) => {
                            setPairManagement(e.target.checked);
                            setPairOffer("");
                            offerVersion.current++;
                            setOfferBusy(false);
                          }}
                        />
                        明确授权这台设备管理云端运行（Manager / Host Admin）
                      </label>
                      {roles.includes("PRIVATE_CONTEXT") && bootstrap?.privacy_scope.includes("PERSONAL") && <label className="v3-check">
                        <input type="checkbox" checked={pairPrivate} onChange={e => {
                          setPairPrivate(e.target.checked); setPairOffer(""); offerVersion.current++; setOfferBusy(false);
                        }} />
                        明确允许这台设备访问本主体已授权的个人内容
                      </label>}
                      <button
                        className="v3-button primary"
                        disabled={offerBusy}
                        onClick={() => void offer()}
                      >
                        {pairManagement
                          ? "生成明确管理权限配对码"
                          : "生成最小权限一次性配对码"}
                      </button>
                      {pairOffer && (
                        <output className="live-pair-code">
                          {pairOffer}
                          <small>
                            120 秒单次使用；离开页面清除，不写日志。
                          </small>
                        </output>
                      )}
                      {devices.map((d) => (
                        <div
                          className="v3-device-binding"
                          key={text(d.device_id)}
                        >
                          <span>
                            {text(d.name)}
                            <small>{d.revoked ? "已撤销" : "已绑定"}</small>
                          </span>
                          {!d.revoked && (
                            <button
                              className="v3-button danger"
                              onClick={() =>
                                void revokeDevice(text(d.device_id))
                              }
                            >
                              撤销
                            </button>
                          )}
                        </div>
                      ))}
                    </>
                  ) : (
                    <Blank title="需要 Host Admin 的明确授权">
                      重要关系不会自动变成设备管理权。普通会话仍可在已获权限内使用。
                    </Blank>
                  )}
                </V3Card>
              </div>
            )}
            {page === "runtime" && (
              <div className="v3-stack">
                <V3Card
                  title="运行状态"
                  action={<button className="v3-button soft" disabled={!connected}
                    onClick={() => void refresh().catch(() => {})}>重新读取运行状态</button>}
                >
                  <ConnectionView
                    runtime={runtimeStatus}
                    gateway={gatewayObservation}
                    roles={roles}
                    showNext
                  />
                  <p className="v3-muted">{maintenanceEntryUnavailable}</p>
                  <details className="v3-technical">
                    <summary>运行元数据与诊断</summary>
                    {observedHost && Object.keys(observedHost).length > 0 ? <dl className="v3-facts">
                      {Object.entries(observedHost).map(([k, v]) => (
                        <div key={k}>
                          <dt>{k}</dt>
                          <dd>{text(v)}</dd>
                        </div>
                      ))}
                    </dl> : <p className="v3-muted">暂无可核实的当前运行元数据。</p>}
                  </details>
                  {controls}
                  <p className="v3-muted">
                    仅控制已绑定的原主体，需 Host Admin +
                    服务端单次确认。不会通过 APK 创建 genesis 或执行任意 Shell。
                  </p>
                </V3Card>
                <ReceiptLookup key={`${sessionVersion.current}:${bootstrap?.run_generation}:${healthy}`} connected={healthy}
                  read={async id => {
                    const version=sessionVersion.current;
                    const result=await client.current.receipt(id);
                    if(version!==sessionVersion.current)throw new V2Error("SESSION_REVOKED");
                    return result;
                  }}/>
                <DataConsole key={`${bootstrap?.run_generation}:${privacy.current}:${healthy}`} read={p => client.current.view(p)} connected={healthy}/>
                {admin && healthy && typeof hostState.release_id === "string" && Array.isArray(data.registered_releases) && (
                  <HostReleaseControls active={hostState.release_id} registered={data.registered_releases}
                    disabled={busy || priorityBusy} onRequest={(operation, id) => void host(operation, id)} />
                )}
                <V3Card title="当前活动与未确认结果">
                  <RecordCards items={items} />
                </V3Card>
              </div>
            )}
            {page === "settings" && (
              <div className="v3-settings">
                <label className="v3-search">
                  <Search size={18} />
                  <input
                    aria-label="搜索设置"
                    placeholder="搜索外观、通知、连接…"
                    value={settingsSearch}
                    onChange={(e) => setSettingsSearch(e.target.value)}
                  />
                </label>
                {(!settingsSearch ||
                  "外观晨雾月光主题字号动画角色窗口名称".includes(settingsSearch)) && (
                  <V3Card title="空间外观" eyebrow="MAKE YOURSELF AT HOME">
                    <label className="v3-setting-row">
                      <span><strong>窗口名称</strong><small>{windowName.available ? "只保存在这台设备，不改变主体身份。" : "本地保存不可用，名称只在当前页面有效。"}</small></span>
                      <input aria-label="窗口名称" maxLength={32} value={windowName.value}
                        onChange={(event) => updateWindowName(event.target.value)}
                        onBlur={() => updateWindowName(windowName.value.trim() || "Nana Space")}/>
                    </label>
                    <div className="v3-theme-grid">
                      {(
                        [
                          ["light", "晨雾", "柔亮的薰衣草与微光"],
                          ["dark", "月光", "深蓝紫里的安静时刻"],
                          ["system", "跟随系统", "随你的设备一起变换"],
                        ] as const
                      ).map(([id, name, note]) => (
                        <button
                          aria-pressed={prefs.theme === id}
                          className={`v3-theme-option ${prefs.theme === id ? "selected" : ""}`}
                          key={id}
                          onClick={() => setPrefs((p) => ({ ...p, theme: id }))}
                        >
                          <span className={`v3-theme-swatch ${id}`}>
                            {id === "light" ? (
                              <Sun size={21} />
                            ) : id === "dark" ? (
                              <Moon size={21} />
                            ) : (
                              <Monitor size={21} />
                            )}
                          </span>
                          <strong>{name}</strong>
                          <small>{note}</small>
                        </button>
                      ))}
                    </div>
                    <div className="v3-setting-row">
                      <span>
                        <strong>文字大小</strong>
                        <small>只改变这台设备的阅读体验</small>
                      </span>
                      <select
                        aria-label="文字大小"
                        value={prefs.fontScale}
                        onChange={(e) =>
                          setPrefs((p) => ({
                            ...p,
                            fontScale: Number(e.target.value),
                          }))
                        }
                      >
                        {[0.9, 1, 1.1, 1.2].map((n) => (
                          <option key={n} value={n}>
                            {Math.round(n * 100)}%
                          </option>
                        ))}
                      </select>
                    </div>
                    <label className="v3-setting-row">
                      <span>
                        <strong>柔和动画</strong>
                        <small>同时尊重系统 reduced-motion</small>
                      </span>
                      <input
                        type="checkbox"
                        checked={prefs.motion}
                        onChange={(e) =>
                          setPrefs((p) => ({ ...p, motion: e.target.checked }))
                        }
                      />
                    </label>
                    <label className="v3-setting-row">
                      <span>
                        <strong>显示角色</strong>
                        <small>形象是表达层，不改写真实心情</small>
                      </span>
                      <input
                        type="checkbox"
                        checked={prefs.avatar}
                        onChange={(e) =>
                          setPrefs((p) => ({ ...p, avatar: e.target.checked }))
                        }
                      />
                    </label>
                  </V3Card>
                )}
                {(!settingsSearch ||
                  "交流风格人设偏好简短倾听玩笑".includes(settingsSearch)) && (
                  <V3Card
                    title="交流方式"
                    eyebrow="PREFERENCES, NOT A NEW IDENTITY"
                  >
                    <p className="v3-muted">
                      这是你的交流偏好草稿。不会改写主体身份、共同历史或独立判断；当前没有服务端偏好写入接口。
                    </p>
                    <div className="v3-tag-row">
                      {["短一点", "多倾听", "轻松一点", "需要时直说"].map(
                        (s) => (
                          <button
                            className={`v3-chip ${styleDraft.includes(s) ? "selected" : ""}`}
                            aria-pressed={styleDraft.includes(s)}
                            key={s}
                            onClick={() =>
                              setStyleDraft((xs) =>
                                xs.includes(s)
                                  ? xs.filter((x) => x !== s)
                                  : [...xs, s],
                              )
                            }
                          >
                            {s}
                          </button>
                        ),
                      )}
                    </div>
                    <button
                      className="v3-button soft"
                      onClick={() =>
                        notify(
                          "交流偏好仅在本页草稿中选择；后端支持后才可授权同步。",
                        )
                      }
                      disabled={!styleDraft.length}
                    >
                      查看草稿状态
                    </button>
                    <small>离开设置即清除；未修改云端。</small>
                  </V3Card>
                )}
                {(!settingsSearch ||
                  "通知安静忙交流权限".includes(settingsSearch)) && (
                  <V3Card title="安静、通知与边界">
                    <label className="v3-setting-row">
                      <span>
                        <strong>本机安静偏好</strong>
                        <small>仅本地显示偏好，不冒充 Core BUSY 状态</small>
                      </span>
                      <input
                        type="checkbox"
                        checked={prefs.quiet}
                        onChange={(e) =>
                          { const quiet = e.target.checked;
                            setPrefs((p) => ({ ...p, quiet }));
                            if (isNative()) void nativePort.notificationQuiet({ quiet }).catch(fail);
                          }
                        }
                      />
                    </label>
                    <p>{notifications}</p>
                    {isNative() ? (
                      <div className="v3-actions">
                        <button className="v3-button soft" onClick={() =>
                          void nativePort.notificationPermission().then((r) => {
                            if (!r.granted) throw new V2Error('NOTIFICATION_PERMISSION_REQUIRED');
                            return nativePort.notificationQuiet({ quiet: prefs.quiet });
                          })
                            .then(() => nativePort.backgroundNotifications({ enabled: true }))
                            .then(() => setNotifications("后台动态提醒已安排：系统约每15分钟检查一次，可因省电而延迟；只提醒有来源的分享候选，不显示私人正文。实机送达尚待验证。"))
                            .catch(fail)
                        }>开启后台动态提醒</button>
                        <button className="v3-button soft" onClick={() =>
                          void nativePort.backgroundNotifications({ enabled: false })
                            .then(() => setNotifications("后台动态提醒已关闭。"))
                            .catch(fail)
                        }>关闭后台提醒</button>
                        <button
                          className="v3-button soft"
                          onClick={() =>
                            void nativePort
                              .notificationPermission()
                              .then((r) =>
                                setNotifications(
                                  r.granted
                                    ? "前台通知权限已授权；后台推送尚未资格"
                                    : "系统通知权限未授权",
                                ),
                              )
                              .catch(fail)
                          }
                        >
                          请求系统通知权限
                        </button>
                        <button
                          className="v3-button soft"
                          onClick={() =>
                            void nativePort
                              .notifyForeground({
                                event_id: "local-test." + crypto.randomUUID(),
                                page: "chat",
                              })
                              .then(() =>
                                notify(
                                  "已请求本机测试通知；请在手机核对，不代表后台送达。",
                                ),
                              )
                              .catch(fail)
                          }
                        >
                          发送本机通知测试（无正文）
                        </button>
                      </div>
                    ) : (
                      <p className="v3-muted">
                        网页通知未接入，不会自动请求设备权限。
                      </p>
                    )}
                    <div className="v3-actions">
                      {(
                        [
                          "BUSY",
                          "AVAILABLE",
                          "PAUSE",
                          "RESUME",
                          "REVOKE",
                        ] as const
                      ).map((op) => (
                        <button
                          className="v3-button soft"
                          key={op}
                          disabled={!manager || !healthy || priorityBusy || (busy && op === "RESUME")}
                          onClick={() => {
                            if (
                              op !== "REVOKE" ||
                              window.confirm(
                                "确认撤销当前本地执行授权？不会抹去主体的判断。",
                              )
                            )
                              void command(op);
                          }}
                        >
                          {
                            {
                              BUSY: "我现在忙",
                              AVAILABLE: "我有空了",
                              PAUSE: "暂停自主调度",
                              RESUME: "恢复调度",
                              REVOKE: "撤销本地执行授权",
                            }[op]
                          }
                        </button>
                      ))}
                    </div>
                    <small>
                      这些云端动作需要 Manager
                      权限；本机偏好与正式执行授权分开。
                    </small>
                  </V3Card>
                )}
                {(!settingsSearch ||
                  "连接模型备份设备账号退出".includes(settingsSearch)) && (
                  <V3Card title="连接与管理">
                    <div className="v3-settings-links">
                      {(
                        [
                          ["models", "模型与能力路由"],
                          ["devices", "设备与会话权限"],
                          ["backup", "备份与恢复资格"],
                          ["runtime", "运行管理"],
                        ] as const
                      ).map(([p, s]) => (
                        <button key={p} onClick={() => go(p)}>
                          <span>{s}</span>
                          <ChevronRight size={17} />
                        </button>
                      ))}
                    </div>
                    {controls}
                    <p className="v3-muted">
                      运行管理始终由宿主确认；这里只是入口，没有第二套主体权限。
                    </p>
                  </V3Card>
                )}
              </div>
            )}
            {admin && hostConfirming > 0 && page !== "chat" && (
              <p role="status">等待宿主授权，尚未提交操作。</p>
            )}
            {admin && pendingRecovery.length > 0 && page !== "chat" && (
              <section className="v3-card" aria-label="待核验宿主操作">
                <h2>待核验宿主操作</h2>
                {pendingRecovery.map(entry => (
                  <div key={entry.id}>
                    <dl className="v3-facts"><div><dt>{recoveryLabels[entry.operation]}{entry.releaseId && ` · ${entry.releaseId}`}</dt><dd>{entry.id}</dd></div></dl>
                    <p role="status">{hostProgressLabels[entry.progress ?? "UNKNOWN"]}
                      {entry.dispatched !== undefined && (entry.dispatched ? " 已派发。" : " 未派发。")}
                    </p>
                    <button className="v3-button soft" disabled={!healthy || busy || priorityBusy || entry.checking}
                      onClick={() => void verifyHostRecovery(entry)}>
                      {entry.checking ? "正在核验…" : "核验宿主回执"}
                    </button>
                    {entry.error && <p role="status">{entry.error}</p>}
                  </div>
                ))}
              </section>
            )}
            {receipt && page !== "chat" && (
              <details className="live-receipt v3-technical">
                <summary>{`最近操作 · ${({VERIFIED:"已完成", UNKNOWN:"待确认", REJECTED:"未执行", FAILED:"执行失败", REVOKED:"已撤回", REQUESTED:"处理中"} as Record<string,string>)[String(receipt.state)] || "查看详情"}`}</summary>
                <button
                  className="button"
                  disabled={busy}
                  onClick={() => void verifyLatestReceipt()}
                >
                  核验当前回执
                </button>
                {receipt.operation === "BACKUP" && page !== "backup" && (
                  <button className="button" onClick={() => go("backup")}>查看这份备份</button>
                )}
                <dl className="v3-facts">
                  <div>
                    <dt>请求</dt>
                    <dd>{text(receipt.receipt_id)}</dd>
                  </div>
                  <div>
                    <dt>是否已提交</dt>
                    <dd>{text(receipt.dispatch_happened)}</dd>
                  </div>
                  <div>
                    <dt>错误</dt>
                    <dd>{text(receipt.error || "以当前核验为准")}</dd>
                  </div>
                </dl>
                <small>结果不明确时请先核验，不会重复提交。</small>
              </details>
            )}
            {page !== "chat" && (
              <footer className="v3-footer">
                <span>✧ 同一段生活 · 许多种相遇</span>
                {connected ? (
                  <button onClick={() => go("settings")}>
                    空间设置 <ChevronRight size={14} />
                  </button>
                ) : (
                  <button onClick={() => setBrowsing(false)}>
                    连接已有主体 <ArrowUpRight size={14} />
                  </button>
                )}
              </footer>
            )}
            {bootstrap && page !== "chat" && (
              <details className="live-identity v3-identity">
                <summary>身份与来源信息</summary>
                <span>{bootstrap.subject_id}</span>
                <small>
                  身份延续标识 {bootstrap.lineage_binding} ·{" "}
                  {snapshot?.coverage || "等待当前投影"}
                </small>
              </details>
            )}
          </>
        )}
      </main>
      {(connected || browsing) && (
        <nav className="v3-bottom-nav" aria-label="移动端导航">
          {(["home", "chat", "memories", "models"] as const).map((p) => {
            const Icon = v3Icons[p];
            return (
              <button
                key={p}
                aria-current={page === p ? "page" : undefined}
                className={page === p ? "selected" : ""}
                onClick={() => go(p)}
              >
                <Icon size={21} />
                <span>
                  {
                    {
                      home: "空间",
                      chat: "聊天",
                      memories: "记忆",
                      models: "模型",
                    }[p]
                  }
                </span>
              </button>
            );
          })}
          <button
            aria-label="打开更多导航"
            className={
              !["home", "chat", "memories", "models"].includes(page)
                ? "selected"
                : ""
            }
            onClick={() => setNav(true)}
          >
            <Menu size={21} />
            <span>更多</span>
          </button>
        </nav>
      )}
      {notice && (
        <div className="v3-toast" role="status">
          <Sparkles size={17} />
          <span>{notice}</span>
          <button aria-label="关闭提示" onClick={() => setNotice("")}>
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
