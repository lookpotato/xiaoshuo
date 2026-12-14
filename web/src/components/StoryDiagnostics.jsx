const labels = {
  director: "规划", characters: "人物线", author_room: "作者房间", scene_seed: "场景粗稿",
  draft: "扩写", deep_edit: "深编", reader: "审读", repair: "返修", continuity: "连续性",
  overview_sync: "总览同步", overview_learning: "经验总结",
};

export default function StoryDiagnostics({ data }) {
  if (!data) return null;
  const [latest] = data.memory;
  return <article className="panel human-guide" aria-label="写前核对">
    <div className="panel-head">
      <div><p className="eyebrow">STORY NOTES</p><h2>写前核对</h2></div>
      <span className="local-badge">本书经验 {data.lesson_count} 条</span>
    </div>
    {latest?.warning && <p role="status">第 {latest.chapter} 章 · {latest.warning}</p>}
    {data.memory.length > 0 && <section className="overview-comparison">
      <h3>正文与接力</h3>
      <p>待办只代表该章结束时的状态。展开查看引文，再核对后文是否已经解决。</p>
      {data.memory.map((m) => <details key={m.chapter}>
        <summary>第 {m.chapter} 章 · {m.facts.length} 条引文 · {m.facts.filter(f => f.status === "pending").length} 项当时待办{m.warning ? " · 待复核" : ""}</summary>
        {m.warning && <p>{m.warning}</p>}
        {m.facts.map((f, i) => <div key={i}>
          <strong>{f.status === "pending" ? "当时待办" : "已发生"} · {f.fact}</strong>
          <p>「{f.quote}」</p>
        </div>)}
        {m.ending && <p style={{whiteSpace: "pre-wrap"}}>章末摘录{"\n"}{m.ending}</p>}
      </details>)}
    </section>}
    {data.runs.length > 0 && <section className="overview-comparison">
      <h3>总览运行记录</h3>
      {data.runs.map(r => <details key={r.run}>
        <summary>第 {Number(r.run.split("-")[0])} 章 · 返修尝试 {r.attempts} 次 · {r.blocking == null ? "暂无完整审读" : "末次审读阻塞 " + r.blocking + " 项"}</summary>
        <p>运行包 {r.run}。记录仅对应当时的候选稿。</p>
        {r.stages.length ? r.stages.map(s => <p key={s.name}>
          <strong>{labels[s.name] || s.name}</strong> · {s.calls} 次调用 · {s.seconds} 秒 · 失败 {s.failed} 次
        </p>) : <p>该运行包暂无阶段耗时数据。</p>}
      </details>)}
    </section>}
    {data.lessons.length > 0 && <section className="overview-comparison">
      <details><summary>查看本书经验库末尾 {data.lessons.length} 条</summary>
        {data.lessons.map((l, i) => <div key={i}>
          <strong>{l.principle}</strong>
          {l.applies_when && <p>适用情境 · {l.applies_when}</p>}
          {l.avoid && <p>避免误用 · {l.avoid}</p>}
        </div>)}
      </details>
    </section>}
  </article>;
}
