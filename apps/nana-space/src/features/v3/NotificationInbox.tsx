import { object } from "../../data/v2";
import { V3Card } from "./LifeViews";

export function NotificationInbox({data, supported, openHome}: {
  data: Record<string, unknown> | null;
  supported: boolean;
  openHome: () => void;
}) {
  let message = supported ? "通知信箱状态未知。" : "当前会话无法读取通知信箱。";
  let count = 0;
  if (supported && data?.state === "SOURCE_CHANGED_REFRESH_REQUIRED") {
    message = "通知来源已变化，请重新读取状态。";
  } else if (supported && data?.private_body_in_notification === false && Array.isArray(data.items)) {
    if (data.state === "SILENT_RECIPIENT_REST" || data.state === "SILENT_UNAVAILABLE_BUSY_OR_QUIET") {
      message = "当前保持安静，暂不显示提醒。";
    } else if (data.state === "SUBSCRIPTION_HINTS_NOT_SOCIAL_DELIVERY") {
      count = new Set(data.items.map(object).filter(item =>
        item.kind === "SHARED_CANDIDATE_AVAILABLE" && item.page === "home" &&
        typeof item.event_id === "string" && /^[A-Za-z0-9._:-]{1,96}$/.test(item.event_id),
      ).map(item => item.event_id)).size;
      if (count) message = `有 ${count} 条分享提示，可前往生活空间查看。`;
      else if (!data.items.length) message = "暂无分享提示。";
    }
  }
  return (
    <V3Card title="分享提示">
      <p role="status">{message}</p>
      {count > 0 && <button type="button" className="v3-button soft" onClick={openHome}>查看生活空间</button>}
      <p className="v3-muted">信箱显示当前提示。可见的分享候选在生活空间查看。</p>
    </V3Card>
  );
}
