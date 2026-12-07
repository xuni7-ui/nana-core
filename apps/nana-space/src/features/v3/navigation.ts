import type { LivePage } from "../../data/v2";

/** UI destinations reuse finite v2 views; they never add native/API operations. */
export const destinations = {
  home: ["生活空间", "home"],
  chat: ["聊聊", "chat"],
  memories: ["记忆与我们", "memories"],
  models: ["模型中心", "settings"],
  room: ["小房间", "home"],
  journal: ["生活动态", "journal"],
  goals: ["小小计划", "goals"],
  world: ["世界探索", "world"],
  bilibili: ["B站与看世界", "world"],
  growth: ["成长足迹", "growth"],
  notifications: ["通知信箱", "journal"],
  devices: ["设备与连接", "devices"],
  backup: ["备份与连续性", "runtime"],
  runtime: ["运行与边界", "runtime"],
  settings: ["设置中心", "settings"],
} as const satisfies Record<string, readonly [string, LivePage]>;
export type Destination = keyof typeof destinations;
export const destinationKeys = Object.keys(destinations) as Destination[];

const spaces: ReadonlyArray<{ title: string; pages: readonly Destination[] }> = [
  { title: "共同生活空间", pages: ["home", "chat", "room", "journal", "memories"] },
  { title: "专业控制中心", pages: ["models", "devices", "runtime", "backup", "settings"] },
  { title: "奈奈自主工作台", pages: ["goals", "growth", "world", "bilibili"] },
];
const searchTerms: Partial<Record<Destination, string>> = {
  chat: "聊天 对话 发送 语音",
  memories: "检索 来源 经历 撤回",
  models: "配置 API Key 服务商 模型 路由 费用 token provider",
  devices: "平台 QQ 设备 连接 权限",
  runtime: "运行 资源 健康 诊断 重启",
  backup: "版本 快照 恢复 迁移 连续性",
  settings: "设置 主题 外观 字号 窗口",
  goals: "任务 目标 计划",
  growth: "学习 能力 技能 成长",
  world: "感知 视觉 世界 来源 视频",
};
export function navigationSpaces(query: string) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return spaces.map(({ title, pages }) => ({
    title,
    pages: pages.filter((page) => {
      const text = `${title} ${destinations[page][0]} ${page} ${searchTerms[page] ?? ""}`.toLowerCase();
      return words.every((word) => text.includes(word));
    }),
  })).filter((space) => space.pages.length > 0);
}

export function destination(value: string): Destination {
  return Object.hasOwn(destinations, value) ? (value as Destination) : "home";
}
export const sourcePage = (page: Destination): LivePage =>
  destinations[page][1];
