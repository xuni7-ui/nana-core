import { object } from "../../data/v2";

const states: Record<string, string> = {
  GENERATED: "候选待测试",
  TESTING: "测试中",
  TESTED: "测试通过，待审核",
  ACTIVE: "已审核 · 当前运行资格待宿主确认",
  REJECTED: "测试未通过",
  SUSPENDED: "已暂停",
  RETIRED: "已退役",
};

export function SkillVersions({ versions }: { versions: unknown[] }) {
  const rows = versions.map(object).filter(skill =>
    typeof skill.record_id === "string" && typeof skill.name === "string" && typeof skill.revision === "number",
  );

  return (
    <section className="v3-card next-skill-versions" aria-label="技能状态">
      <h2>技能状态</h2>
      {rows.length ? (
        <div className="v3-records">
          {rows.map(skill => (
            <article className="v3-record" key={String(skill.record_id)}>
              <div>
                <h3>{String(skill.name)} · v{String(skill.revision)}</h3>
                <span className="v3-chip">{states[String(skill.state)] ?? "状态待核验"}</span>
                {typeof skill.test_cases === "number" && typeof skill.passed_cases === "number" && (
                  <p>已记录测试通过 {skill.passed_cases}/{skill.test_cases}</p>
                )}
                {typeof skill.verified_mismatch_action_id === "string" && (
                  <p>实际调用已核验，结果未达到预期。行动编号 <code>{skill.verified_mismatch_action_id}</code></p>
                )}
                {typeof skill.verified_success_action_id === "string" && (
                  <p>实际调用已核验，结果通过独立验证。行动编号 <code>{skill.verified_success_action_id}</code></p>
                )}
              </div>
            </article>
          ))}
        </div>
      ) : <p>当前授权范围内没有可展示的技能记录。</p>}
    </section>
  );
}
