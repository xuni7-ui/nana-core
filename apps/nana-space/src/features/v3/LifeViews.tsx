import { useState, type ReactNode } from "react";
import {
  ArrowUpRight,
  MessageCircle,
  Sparkles,
  Moon,
  BookOpen,
  Heart,
  ShieldCheck,
  Cloud,
  HardDrive,
  Link2,
  Fingerprint,
  ChevronRight,
  Leaf,
  CircleHelp,
} from "lucide-react";
import { Avatar } from "../../avatar/Avatar";
import type { Destination } from "./navigation";
import type { SharedCandidate } from "../../data/living";
import { object } from "../../data/v2";
import type { Envelope } from "../../data/v2.generated";

export function label(value: unknown, fallback = "尚未提供") {
  return typeof value === "string"
    ? value
    : typeof value === "number" || typeof value === "boolean"
      ? String(value)
      : fallback;
}
const statusNames: Record<string, string> = {
  ACTIVE: "进行中",
  REST: "休息",
  WATCH: "观察",
  WAIT: "等待",
  UNKNOWN: "待核验",
  VERIFIED: "已核验",
  COMPLETE: "已完成",
  COMPLETED: "已完成",
  QUALIFIED: "已资格",
  SUSPENDED: "已暂停",
  RETIRED: "已退役",
  OPEN: "未完成",
  SETTLED: "已安定",
  NO_ACTION: "暂不行动",
  TRANSIENT: "刚浮现的念头",
  INTEREST: "想继续了解",
  DEFERRED: "先放一放",
  PROPOSED: "正在斟酌",
  ABANDONED: "已经放下",
  EXPIRED: "暂时淡出",
  SEEKING: "想找人聊聊",
  QUIET: "想安静一会儿",
  SATURATED: "交流暂时够了",
  RECOVERING: "先缓一缓",
};
const sectionNames: Record<string, string> = {
  activities:"正在做的事", experience:"经历", interests:"兴趣", concerns:"当前关注",
  needs:"此刻的需要", affect:"交流状态", relationship:"关系与牵挂", goals:"目标与计划",
  decisions:"自己的判断", learning:"学习与成长", skills:"学会的本领", world:"世界观察",
  source_lifecycle:"来源变化", provenance:"来源", runtime:"运行近况", health:"运行状况",
  provider:"认知资源", authority:"执行权限", queue:"待办机会", unknown:"待核验事项",
};
const categoryNames: Record<string, string> = {
  OPEN_CONCERN:"心里惦记着的事", WORLD_CONCERN:"心里惦记着的事", CONCERN:"当前关注",
  EXPERIENCE_NEED:"从经历中发现的需要", SOCIAL_APPETITE:"这会儿想怎样相处",
  VERIFIED_OUTCOME:"已经核验的经历", METHOD_LESSON:"从经历中提炼的方法",
  WORLD_BELIEF:"对事情的理解", GOAL:"想推进的事", JUDGMENT:"这一次的判断",
  CODE_SKILL:"已有的能力", MEMORY:"记忆来源", COGNITION_ATTEMPT:"一次思考",
};
const learningMethodStates: Readonly<Partial<Record<string, string>>> = {
  CANDIDATE: "候选 · 待验证",
  TESTED: "测试通过 · 待启用",
  ACTIVE: "已启用",
  SUSPENDED: "已暂停",
  RETIRED: "已退役",
  REJECTED: "验证未通过",
};
export const statusLabel = (x: unknown) => statusNames[label(x)] || label(x);
export function V3Card({
  title,
  eyebrow,
  children,
  className = "",
  action,
}: {
  title: string;
  eyebrow?: string;
  children: ReactNode;
  className?: string;
  action?: ReactNode;
}) {
  return (
    <section className={`v3-card ${className}`}>
      <div className="v3-card-title">
        <div>
          {eyebrow && <span className="v3-eyebrow">{eyebrow}</span>}
          <h2>{title}</h2>
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
export function Blank({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="v3-blank">
      <span className="v3-blank-icon">
        <Sparkles size={22} />
      </span>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}
export function RecordCards({
  items,
  empty = "这里还没有可展示的片刻",
}: {
  items: Record<string, unknown>[];
  empty?: string;
}) {
  const [limit, setLimit] = useState(12);
  if (!items.length)
    return (
      <Blank title={empty}>
        等待 Core 的有来源记录。留白也很好，不用故事填满它。
      </Blank>
    );
  return (
    <>
      <div className="v3-records">
        {items.slice(0, limit).map((r, i) => (
          <article className="v3-record" key={label(r.reference) + i}>
            <span className="v3-record-icon">
              <Leaf size={18} />
            </span>
            <div>
              <div className="v3-record-head">
                <span>{sectionNames[label(r.section)] || "近况记录"}</span>
                <span className="v3-chip">
                  {r.section === "learning" && r.category === "METHOD_LESSON"
                    ? learningMethodStates[label(r.state)] ?? "状态待核验"
                    : statusLabel(r.state)}
                </span>
              </div>
              <h3>{categoryNames[label(r.category)] || "近况记录"}</h3>
              <details>
                <summary>
                  查看来源 <ChevronRight size={13} />
                </summary>
                <small>原始分类：{label(r.section)} / {label(r.category)}</small>
                <small>原始状态：{label(r.state)}</small>
                {typeof r.as_of_us === "number" && r.as_of_us > 0 && <small>记录时间：{new Date(r.as_of_us / 1000).toLocaleString()}</small>}
                <code>{label(r.reference)}</code>
                {Array.isArray(r.source_memory_ids) &&
                  r.source_memory_ids.map((s, n) => (
                    <small key={n}>{label(s)}</small>
                  ))}
              </details>
            </div>
          </article>
        ))}
      </div>
      {items.length > limit && (
        <button
          className="v3-button ghost"
          onClick={() => setLimit((n) => n + 12)}
        >
          再看一些（{items.length - limit}）
        </button>
      )}
    </>
  );
}
export function LearningMethods({
  items,
  coverage,
}: {
  items: Record<string, unknown>[];
  coverage?: Envelope["coverage"];
}) {
  const methods = coverage === "CURRENT"
    ? items.filter(item => item.section === "learning" && item.category === "METHOD_LESSON")
    : [];
  const message = coverage === undefined ? "正在读取学习记录"
    : coverage === "BLOCKED_SCOPE" ? "当前会话没有读取学习记录的权限"
    : coverage === "STALE" ? "学习记录有待刷新"
    : coverage === "CURRENT" || coverage === "NO_DATA" ? "当前可见范围暂无学习方法记录"
    : "暂时无法确认学习记录";
  return (
    <V3Card title="近期学习方法">
      {methods.length ? <RecordCards items={methods} /> : <p role="status">{message}</p>}
    </V3Card>
  );
}
const shareReceptionLabels: Readonly<Partial<Record<string, string>>> = {
  ELIGIBLE: "当前接收条件已满足，仍保留为分享候选。",
  DEFER_BUSY: "知道你正忙，先留在这里。",
  DEFER_RECIPIENT_REST: "接收方正在休息，先留在这里。",
  DEFER_QUIET_WINDOW: "当前是安静时段，先留在这里。",
  UNKNOWN_AVAILABILITY: "还不确定你是否方便，先留待以后。",
  SAVE_FOR_LATER_UNKNOWN_AVAILABILITY: "还不确定你是否方便，先留待以后。",
  SAVE_FOR_LATER_NO_SURFACE: "当前没有符合范围的私聊入口。",
  DENY_RECIPIENT: "当前接收方不在可投递范围内。",
  DENY_PRIVACY: "当前投递范围不允许这条分享。",
};

export function HomeView({
  items,
  ready,
  connected,
  room,
  go,
  avatar = true,
  shares = [],
}: {
  items: Record<string, unknown>[];
  ready: boolean;
  connected: boolean;
  room?: boolean;
  go: (p: Destination) => void;
  avatar?: boolean;
  shares?: SharedCandidate[];
}) {
  const activities = items.filter((x) =>
    /activit|experience|interest|concern/i.test(label(x.section)),
  );
  const appetite = ready ? items.find(x => x.section === "affect" && x.category === "SOCIAL_APPETITE") : undefined;
  const rhythm: Record<string, {text: string; expression: string}> = {
    OPEN: {text: "愿意聊聊天", expression: "neutral"},
    SEEKING: {text: "想找人聊聊", expression: "smile"},
    QUIET: {text: "这会儿想安静一会儿", expression: "neutral"},
    SATURATED: {text: "这会儿更想静一静", expression: "neutral"},
    RECOVERING: {text: "先缓一缓，等会儿再聊", expression: "sleepy"},
  };
  const tone = appetite ? rhythm[label(appetite.state)] : undefined;
  return (
    <div className={`v3-home ${room ? "v3-room-page" : ""}`}>
      <section className="v3-hero">
        <div className="v3-hero-copy">
          <span className="v3-eyebrow">
            {room
              ? "A LITTLE ROOM, A CONTINUOUS LIFE"
              : "YOUR LITTLE CORNER OF THE UNIVERSE"}
          </span>
          <h1>
            {room ? (
              <>
                小房间<span>安静相伴，也各自生长。</span>
              </>
            ) : (
              <>
                把日常，
                <br />
                慢慢过成<span className="v3-gradient-text">我们的故事。</span>
              </>
            )}
          </h1>
          <p>
            {connected
              ? ready
                ? "这个窗口连接着同一段持续的生活。近况与关心，都有来处。"
                : "已经连接，正在等待最新近况。"
              : "连接之后，真实的生活、记忆和共同经历会在这里慢慢出现。"}
          </p>
          <div className="v3-inline">
            <button className="v3-button primary" onClick={() => go("chat")}>
              <MessageCircle size={17} />
              开始聊天 <ArrowUpRight size={16} />
            </button>
            <button
              className="v3-button ghost"
              onClick={() => go(room ? "journal" : "room")}
            >
              {room ? "看生活动态" : "走进小房间"} <ChevronRight size={15} />
            </button>
          </div>
          <span className="v3-hero-note">
            <span className={`v3-dot ${ready ? "online" : ""}`} />
            {connected
              ? ready
                ? "入口在线 · 生活仍由主体自主决定"
                : "已绑定 · 状态待确认"
              : "离线浏览 · 没有虚构的生活数据"}
          </span>
        </div>
        <div
          className="v3-room-scene"
          role="img"
          aria-label="小房间，静态角色展示，不代表实时心情"
        >
          <div className="v3-room-window" />
          <span className="v3-room-star one">✧</span>
          <span className="v3-room-star two">✦</span>
          <span className="v3-room-caption">
            A ROOM OF YOUR OWN <span>✧</span>
          </span>
          {avatar ? <Avatar size={180} expression={tone?.expression || "neutral"} className="v4-room-avatar" /> : <Moon className="v3-room-moon" size={140} />}
          <span className="v3-room-plaque">
            <Moon size={15} />
            {tone ? tone.text : "安静留白，等待真实的近况"}
          </span>
        </div>
      </section>
      {shares.length > 0 && <V3Card title="留待分享的片刻" eyebrow="FROM THE SUBJECT’S OWN JUDGMENT">
        <p className="v3-muted">这些分享候选来自主体已有的判断与来源，均尚未送达。</p>
        <div className="v3-records">{shares.map(item => <article className="v3-record" key={item.id}>
          <span className="v3-record-icon"><MessageCircle size={18}/></span>
          <div><div className="v3-record-head"><strong>有来源的分享候选</strong><span className="v3-chip">尚未送达</span></div>
            <p className="v3-muted">{shareReceptionLabels[item.state] ?? "当前接收条件待核实。"}</p>
            <details><summary>查看来源与范围 <ChevronRight size={13}/></summary>
              {item.topic && <small>话题：{item.topic}</small>}
              <code>{item.id}</code><small>原判断：{item.cycleId}</small>
              {item.records.map(id => <small key={id}>支持记录：{id}</small>)}
              {item.memories.map(id => <small key={id}>来源：{id}</small>)}
              <small>当前状态：{item.state} · 尚无外部投递</small>
            </details>
          </div>
        </article>)}</div>
      </V3Card>}
      <section className="v3-card v4-living-tone" aria-label="有来源的生活节奏">
        <div>
          <span className="v3-eyebrow">A PERSONAL PACE</span>
          <h2>{tone ? tone.text : "此刻，不预设主体的心情。"}</h2>
          <p>{tone ? "从已有的经历与判断里，看看最近的交流节奏。" : "没有明确近况时，就留一点安静。"}</p>
        </div>
        {appetite && <details><summary>看看这份近况的来源</summary>
          <small>{appetite.as_of_us ? new Date(Number(appetite.as_of_us) / 1000).toLocaleString() : "时间尚未提供"}</small>
          <code>{label(appetite.record_id, "暂未提供支持记录")}</code>
        </details>}
      </section>
      <div className="v3-home-links">
        {(
          [
            [Heart, "共同记忆", "有来处的每一个片刻", "memories"],
            [Sparkles, "主体的世界", "兴趣、发现与自己的生活", "world"],
            [BookOpen, "成长足迹", "真正学会，才留下脚印", "growth"],
          ] as const
        ).map(([Icon, title, subtitle, p]) => (
          <button key={p} className="v3-quick-card" onClick={() => go(p)}>
            <span className="v3-quick-icon">
              <Icon size={21} />
            </span>
            <span>
              <strong>{title}</strong>
              <small>{subtitle}</small>
            </span>
            <ArrowUpRight size={17} />
          </button>
        ))}
      </div>
      <div className="v3-two-column">
        <V3Card
          title="最近的生活"
          eyebrow="LITTLE MOMENTS"
          action={
            <button className="v3-text-button" onClick={() => go("journal")}>
              全部动态 <ArrowUpRight size={14} />
            </button>
          }
        >
          <RecordCards items={activities.slice(0, 4)} />
        </V3Card>
        <V3Card title="在一起，也留一点空间" eyebrow="SHARED & INDEPENDENT">
          <div className="v3-gentle-note">
            <Moon size={27} />
            <h3>不必每一刻都做些什么。</h3>
            <p>
              可以探索，也可以休息。你忙的时候，这里会留着一个不催促的入口。
            </p>
            <button className="v3-button soft" onClick={() => go("settings")}>
              安静与交流设置 <ChevronRight size={15} />
            </button>
          </div>
        </V3Card>
      </div>
      {room && (
        <V3Card title="房间里的未来" eyebrow="ROOM EXTENSIONS">
          <div className="v3-inline">
            {["Live2D 表情", "换装", "桌面小组件", "实时语音", "小游戏"].map(
              (s) => (
                <span className="v3-chip" key={s}>
                  {s} · 预留
                </span>
              ),
            )}
          </div>
          <p className="v3-muted">
            沿用 AvatarDriver
            表达接口；它们不会拥有独立记忆、情绪权威或第二个主体。
          </p>
        </V3Card>
      )}
    </div>
  );
}
function backupSaveStatus(receipt: Record<string, unknown>) {
  if (receipt.state === "VERIFIED" && receipt.dispatch_happened === true) return "已保存";
  if (receipt.state === "FAILED" || receipt.state === "REJECTED" || receipt.state === "REVOKED")
    return "未确认保存";
  if (receipt.state === "REQUESTED" || receipt.state === "ADMITTED" || receipt.state === "RUNNING")
    return "处理中";
  return "保存结果待核验";
}

export function BackupView({
  status,
  recentReceipt,
  canBackup,
  busy,
  backup,
  readReceipt,
}: {
  status?: Record<string, unknown> | null;
  recentReceipt: Record<string, unknown> | null;
  canBackup: boolean;
  busy: boolean;
  backup: () => void;
  readReceipt: (id: string) => Promise<Record<string, unknown>>;
}) {
  const [selection, setSelection] = useState<{id: string; receipt?: Record<string, unknown>; error?: string}>();
  const rows = status?.scope === "OWN_CALLER_METADATA_ONLY" && Array.isArray(status.local_receipts)
    ? status.local_receipts.slice(-16).map(object).filter(row =>
      typeof row.receipt_id === "string" && /^[A-Za-z0-9._:-]{1,96}$/.test(row.receipt_id)).reverse()
    : [];
  const selected = rows.find(row => row.receipt_id === (selection?.id ?? recentReceipt?.receipt_id));
  const checking = Boolean(selection && !selection.receipt && !selection.error);
  const detail = selection ? selection.receipt : recentReceipt;
  const verified = detail?.operation === "BACKUP" && detail.receipt_id === selected?.receipt_id &&
    detail.state === "VERIFIED" && detail.dispatch_happened === true;
  const openReceipt = async (id: string) => {
    setSelection({id});
    try {
      const receipt = await readReceipt(id);
      if (receipt.receipt_id !== id || receipt.operation !== "BACKUP" || typeof receipt.dispatch_happened !== "boolean")
        throw new Error("BACKUP_RECEIPT_UNVERIFIED");
      setSelection({id, receipt});
    } catch {
      setSelection({id, error:"暂时无法核验原备份回执。可稍后从清单重查。"});
    }
  };
  return (
    <div className="v3-stack">
      <V3Card title="Core 一致性备份">
        <p className="v3-muted">副本保存在宿主本机。异机交付与恢复验证由宿主另行核验。</p>
        <button className="v3-button primary" disabled={!canBackup || busy} onClick={backup}>
          <HardDrive size={17} />
          请求 Core 一致性备份
        </button>
        <p className="v3-muted">创建备份需要宿主管理员的单次确认。恢复另需授权。</p>
      </V3Card>
      <V3Card title="本机备份清单">
        {rows.length === 0 ? <p>{status ? "当前会话暂无可查询的本机备份回执。" : "备份清单待读取。"}</p>
          : <><p className="v3-muted">显示当前调用者最近的备份回执。</p>
            <div className="v3-stack">{rows.map(row => {
              const id = String(row.receipt_id);
              return <div key={id} className="v3-record">
                <div>
                  <p>{backupSaveStatus(row)}{typeof row.created_at_us === "number" && Number.isSafeInteger(row.created_at_us) && row.created_at_us > 0
                    ? ` · ${new Date(row.created_at_us / 1000).toLocaleString()}` : ""}</p>
                  <code>{id}</code>
                  <div><button className="v3-button soft" disabled={checking} onClick={() => void openReceipt(id)}>
                    查看备份详情
                  </button></div>
                </div>
              </div>;
            })}</div></>}
        {selected && <section className="v3-card" aria-label="备份详情">
          <h3>备份详情</h3>
          {checking && <p role="status">正在核验原备份回执…</p>}
          {selection?.error && <p role="status">{selection.error}</p>}
          <dl className="v3-facts">
            <div><dt>原请求编号</dt><dd>{String(selected.receipt_id)}</dd></div>
            <div><dt>保存状态</dt><dd>{backupSaveStatus(detail ?? selected)}（宿主回执）</dd></div>
            <div><dt>副本校验</dt><dd>{verified
              ? "创建时已校验。Core 已检查数据库完整性、外键和隔离标记。"
              : "等待原备份回执确认创建时的校验。"}</dd></div>
            <div><dt>恢复验证</dt><dd>尚无此副本的恢复验证回执</dd></div>
            <div><dt>备份范围</dt><dd>{verified
              ? "宿主本机的 Core 主体数据库和隐私撤回元数据，副本保持隔离。宿主配置和凭据另行管理。"
              : "这份副本的范围待原备份回执确认。"}</dd></div>
          </dl>
          <p className="v3-muted">如需实际使用副本，请由宿主管理员核对当前文件，并单独验证恢复。</p>
        </section>}
      </V3Card>
    </div>
  );
}
export function describeRuntime(host?: Record<string, unknown>) {
  if (host?.disk_pressure === "LOW_SPACE") return {
    label: "磁盘空间不足", detail: "宿主报告可用空间低于运行要求。",
    next: "请联系宿主管理员检查磁盘空间，再重新读取状态。", ready: false,
  };
  if (["INVALID_FAIL_CLOSED", "STATE_SIZE_LIMIT_STOP", "STATE_GROWTH_LIMIT_STOP"].some(
    state => state === host?.storage_status,
  )) return {
    label: "存储需要检查", detail: "宿主报告存储保护或监测异常。",
    next: "请联系宿主管理员检查存储；先保留现有数据。", ready: false,
  };
  if (host?.supervisor_state === "STOP_LATCHED" && host.stop_latch === true && host.runtime_active === false) return {
    label: "已停机", detail: "宿主已确认停机。",
    next: "如需上线，请由有宿主管理权限的人确认启动。", ready: false,
  };
  if (host?.supervisor_state === "START_TIMEOUT_UNKNOWN" || host?.supervisor_state === "RECOVERY_REVIEW_REQUIRED") return {
    label: "运行状态未知", detail: "宿主报告启动或恢复结果需要核验。",
    next: "请先核验已有操作回执，再重新读取状态。", ready: false,
  };
  if (host?.process_ready === true && host.runtime_active !== false) return {
    label: "已就绪", detail: "宿主已确认主体通过就绪检查。",
    next: "可以回到聊天；已有操作可按原编号核验。", ready: true,
  };
  if (host?.process_ready === false) return {
    label: "未就绪", detail: host.runtime_active === true ? "主体进程仍在运行，尚未通过就绪检查。" : "宿主报告主体未通过就绪检查。",
    next: "重新读取状态；若持续未就绪，请联系宿主管理员查看诊断。", ready: false,
  };
  return {
    label: "运行状态未知", detail: "没有可核实的当前主体运行状态。",
    next: host
      ? "重新读取状态；若仍未知，请联系宿主管理员核对状态来源。"
      : "重新读取状态；若仍失败，请检查与网关的连接。",
    ready: false,
  };
}

export function ConnectionView({
  runtime,
  gateway,
  roles,
  showNext = false,
}: {
  runtime: ReturnType<typeof describeRuntime>;
  gateway: "REACHABLE" | "UNKNOWN" | "DISCONNECTED";
  roles: string[];
  showNext?: boolean;
}) {
  const gatewayLabel = {REACHABLE: "已建立认证连接", UNKNOWN: "连接状态未知", DISCONNECTED: "未连接"}[gateway];
  return (
    <div className="v3-diagnostics">
      {[
        [Link2, "网关连接", gatewayLabel],
        [Cloud, "主体运行", `${runtime.label} · ${runtime.detail}`],
        ...(showNext ? [[CircleHelp, "下一步", runtime.next]] : []),
        [Fingerprint, "会话权限", roles.length ? roles.join(" · ") : "未授权"],
        [CircleHelp, "往返延迟", "按刷新请求实际测量，非 Provider 延迟"],
      ].map(([Icon, title, value]) => {
        const Glyph = Icon as typeof Link2;
        return (
          <div key={String(title)}>
            <Glyph size={19} />
            <span>
              <strong>{String(title)}</strong>
              <small>{String(value)}</small>
            </span>
          </div>
        );
      })}
    </div>
  );
}
