import { useState } from "react";
import { object } from "../../data/v2";

export type HostReleaseOperation = "UPGRADE" | "ROLLBACK";

export function HostReleaseControls({ active, registered, disabled, onRequest }: {
  active: string;
  registered: unknown[];
  disabled: boolean;
  onRequest: (operation: HostReleaseOperation, releaseId: string) => void;
}) {
  const [selected, setSelected] = useState("");
  const releases = registered.map(object).filter(release =>
    typeof release.release_id === "string" && /^[a-z0-9][a-z0-9._-]{0,63}$/.test(release.release_id) &&
    typeof release.source_commit === "string" && /^[a-f0-9]{40}$/.test(release.source_commit),
  );
  const targets = releases.filter(release => release.release_id !== active);
  const target = targets.find(release => release.release_id === selected);

  return (
    <section className="v3-card next-host-release" aria-label="宿主版本管理">
      <h2>宿主版本管理</h2>
      <p>当前版本 <code>{active}</code></p>
      {targets.length ? (
        <>
          <label className="v3-filter-label">
            <span>目标版本</span>
            <select value={target ? selected : ""} onChange={event => setSelected(event.target.value)} disabled={disabled}>
              <option value="">选择宿主已登记的版本</option>
              {targets.map(release => <option key={String(release.release_id)} value={String(release.release_id)}>
                {String(release.release_id)} · {String(release.source_commit).slice(0, 8)}
              </option>)}
            </select>
          </label>
          <p className="v3-muted">提交后由宿主检查目标版本。通过后会短暂停机，并以同一主体重新启动。</p>
          <div className="v3-actions">
            <button className="v3-button" disabled={disabled || !target} onClick={() => onRequest("UPGRADE", selected)}>
              切换到目标版本
            </button>
            <button className="v3-button soft" disabled={disabled || !target} onClick={() => onRequest("ROLLBACK", selected)}>
              回退到目标版本
            </button>
          </div>
        </>
      ) : <p className="v3-muted">宿主尚未登记其他版本。</p>}
    </section>
  );
}
