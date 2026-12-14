import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import LessonReview from "./LessonReview";
import "./ReviewStudio.css";

const modes = ["发现", "抉择", "行动", "交涉", "等待", "余波"];
const colors = ["#277465", "#ad4735", "#3a5e85", "#876642", "#755b89", "#626458"];
const colorFor = mode => colors[modes.indexOf(mode)] || "#aaa396";

function Source({ book, number, quote }) {
  const [body, setBody] = useState(null);
  const [error, setError] = useState("");
  const ref = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    api("/api/review-source?" + new URLSearchParams({ book_id: book.id, chapter: number }), { signal: controller.signal })
      .then(r => { if (!controller.signal.aborted) setBody(r.body); })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [book.id, number]);
  useEffect(() => {
    const mark = ref.current?.querySelector("mark");
    if (mark) ref.current.scrollTop += mark.getBoundingClientRect().top - ref.current.getBoundingClientRect().top - 90;
  }, [body, quote]);
  if (error) return <p role="alert">{error}</p>;
  if (body === null) return <p>正在查找原文…</p>;
  if (quote && !body.includes(quote)) return <p role="alert">该句已变化，请刷新复盘。</p>;
  return <div className="rs-source" tabIndex={0} ref={ref}>{quote ? body.split(quote).map((s,i) =>
    <span key={i}>{i > 0 && <mark>{quote}</mark>}{s}</span>) : body}</div>;
}

function ReadButton({ book, number, quote }) {
  const [open, setOpen] = useState(false);
  return <div>
    <button className="rs-link" type="button" aria-expanded={open}
      onClick={() => setOpen(!open)}>{open ? "收起正文" : "回到第 " + number + " 章原文"}</button>
    {open && <Source book={book} number={number} quote={quote} />}
  </div>;
}

function Rhythm({ data, book }) {
  const rows = data.rows;
  const [selected, select] = useState(rows.length - 1);
  const [metric, setMetric] = useState("hanzi");
  const [page, setPage] = useState(Math.max(0, Math.floor((rows.length - 1) / 30)));
  const row = rows[selected];
  const sample = rows.slice(page * 30, page * 30 + 30);
  const max = Math.max(1, ...rows.map(r => r[metric]));
  const units = metric === "hanzi" ? " 字" : "%";
  const total = rows.reduce((v, r) => v + r.hanzi, 0);
  const count = rows.filter(r => r.reading).length;
  const chart = useRef(null);
  useEffect(() => {
    const box = chart.current;
    const target = box?.querySelector('[aria-pressed="true"]');
    if (target) box.scrollLeft += target.getBoundingClientRect().left - box.getBoundingClientRect().left - box.clientWidth / 2;
  }, [selected]);
  if (!row) return <p className="panel">该范围没有可复盘的唯一正文。</p>;
  const read = row.reading;
  function move(next) { select(next); setPage(Math.floor(next / 30)); }
  return <>
    <section className="panel rs-chart">
      <div className="rs-head">
        <div><h3>{rows.length} 章 · {total.toLocaleString("zh-CN")} 汉字</h3>
          <p className="rs-muted">{count} 章有引文复盘。点选柱形查看当章判断。</p></div>
        <div className="rs-choices">
          <button aria-pressed={metric === "hanzi"} onClick={() => setMetric("hanzi")}>章长</button>
          <button aria-pressed={metric === "quoted"} onClick={() => setMetric("quoted")}>引号内占比</button>
        </div>
      </div>
      {!!data.gaps.length && <p role="status">正文缺失或有多个版本，已跳过第 {data.gaps.join("、")} 章（最多列 50 章）。</p>}
      <div className="rs-head">
        <div className="rs-legend">{[...modes,"未复盘"].map(m => <span key={m}><i style={{ background: colorFor(m) }} />{m}</span>)}</div>
        {rows.length > 30 && <div className="rs-choices">
          <button disabled={!page} onClick={() => move(page * 30 - 1)}>前一组</button>
          <button disabled={(page+1)*30 >= rows.length} onClick={() => move((page+1)*30)}>后一组</button>
        </div>}
      </div>
      <div className="rs-bars" ref={chart}>
        {sample.map((r,i) => <button key={r.number} onClick={() => move(page * 30 + i)}
          aria-label={"第" + r.number + "章 " + r.title + " " + r[metric] + units}
          aria-pressed={r.number === row.number} title={r.title + " · " + r[metric] + units}>
          <i style={{height: Math.max(2, r[metric]*126/max), background: colorFor(r.reading?.mode)}} />
          <small>{r.number}</small>
        </button>)}
      </div>
      <p className="rs-muted">{metric === "hanzi" ? "只统计正文汉字，不含标题、图片和章末元数据。" :
        "按同一行中成对引号内的汉字估算，包含引语、门牌等文字。不能直接当作对白比例。"}</p>
      <article className="rs-reading" key={row.number}>
        <div className="rs-head">
          <h3>第 {row.number} 章　{row.title}</h3>
          <div className="rs-choices">
            <button disabled={!selected} onClick={() => move(selected-1)}>上一章</button>
            <button disabled={selected === rows.length - 1} onClick={() => move(selected+1)}>下一章</button>
          </div>
        </div>
        <p className="rs-muted">{row.hanzi} 字 · 引号内 {row.quoted}% · {row.paragraphs} 个非空行 · 行长中位数 {row.median} 字</p>
        {read ? <>
          <p><b style={{color:colorFor(read.mode)}}>{read.mode} · {read.source}</b>　{read.shift}</p>
          <blockquote>{read.turn_quote}</blockquote>
          {read.expectation && <p><strong>开篇期待</strong>　{read.expectation}</p>}
          {read.payoff && <p><strong>当章回报</strong>　{read.payoff}</p>}
          {read.next && <p><strong>读后余问</strong>　{read.next}</p>}
        </> : <p>缺少与现稿版本和引文均匹配的复盘，暂不判断本章情绪。</p>}
        <ReadButton book={book} number={row.number} quote={read?.turn_quote} />
      </article>
    </section>
    <section className="panel">
      <h3>相似节奏与重复措辞</h3>
      {data.repeated_modes.length ? data.repeated_modes.map(r => <p key={r.start}>
        第 {r.start} 至 {r.end} 章的复盘都以「{r.mode}」为主。可以比较这些场景各自改变了什么。
      </p>) : <p>已有记录中未发现连续三章同一阅读类型。</p>}
      <p className="rs-muted">检查截止章在内最近 12 章的连续相同汉字，至少 7 字。展示最多 8 组，保留有意呼应的线索。</p>
      {!data.repeated_text.length && <p>本段未找到符合条件的重复片段。</p>}
      {data.repeated_text.map(item => <details className="rs-detail" key={item.phrase}>
        <summary>{item.phrase}　<small>第 {item.chapters.join("、")} 章</small></summary>
        <div className="rs-grid">{item.examples.map(ex => <div key={ex.chapter}>
          <p>{ex.sample}</p><ReadButton number={ex.chapter} book={book} quote={item.phrase} />
        </div>)}</div>
      </details>)}
    </section>
  </>;
}

function Agency({ data, book }) {
  const {cards, meetings} = data.board;
  const [filter, setFilter] = useState("");
  return <>
    <section className="panel">
      <h3>他们各自要办的事</h3>
      <p>截至第 {data.through} 章。下列推演供规划参考，只有引文对应的动作已写进正文。若人物后来改变了主意，以最新正文为准。</p>
      {meetings.map(row => <div key={row.contact} className="rs-meeting">
        <strong>{row.actors.join("、")}　→　{row.contact}</strong>
        <p>可能因为不同的事找同一个人。先核对时间、地点和当事人的意愿。</p>
        <button className="rs-link" onClick={() => setFilter(row.contact)}>只看相关行动</button>
      </div>)}
      {!!data.warnings.length && <details><summary>有 {data.warnings.length} 项故事线需要复核</summary>
        {data.warnings.map(w => <p key={w}>{w}</p>)}</details>}
      {!cards.length ? <p>这里暂时没有基于现稿的人物行动推演。</p> :
        <div className="rs-choices"><button aria-pressed={!filter} onClick={() => setFilter("")}>全部</button>
          {[...new Set(cards.map(c => c.actor))].map(p => <button key={p} aria-pressed={filter===p} onClick={() => setFilter(p)}>{p}</button>)}
        </div>}
      {filter && <p className="rs-muted">当前筛选 · {filter} 本人或可能联系此人的行动</p>}
    </section>
    <div className="rs-grid">
      {cards.filter(c => !filter || c.actor === filter || c.contact === filter).map(c =>
        <article className="panel" key={c.thread}>
          <p className="eyebrow">第 {c.chapter} 章 · {c.thread}</p><h3>{c.actor}</h3><p>{c.observed}</p>
          <blockquote>{c.quote}</blockquote>
          <p><strong>想办成</strong>　{c.goal}</p><p><strong>还不知道</strong>　{c.unknown}</p>
          <div className="rs-maybe"><b>可能的下一步</b><p>{c.next}</p><p>消息去向 · {c.route}</p></div>
          <ReadButton number={c.chapter} quote={c.quote} book={book}/>
        </article>)}
    </div>
  </>;
}

export default function ReviewStudio({ book }) {
  const [tab, setTab] = useState("节奏");
  const [through, setThrough] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const last = Math.max(0, book.next_chapter_number - 1);
  useEffect(() => {
    const controller = new AbortController();
    setData(null); setError("");
    api("/api/review-studio?" + new URLSearchParams({ book_id: book.id, through }), {signal:controller.signal})
      .then(r => {if (!controller.signal.aborted) setData(r);})
      .catch(e => {if (!controller.signal.aborted) setError(e.message);});
    return () => controller.abort();
  }, [through, last, book.id, refresh]);
  return <div className="review-studio">
    <div className="rs-head rs-title">
      <div><p className="eyebrow">STORY REVIEW</p><h2>创作复盘</h2></div>
      <div className="rs-choices">
        {["节奏","人物行动","经验复核"].map(t => <button key={t} aria-pressed={tab===t} onClick={() => setTab(t)}>{t}</button>)}
      </div>
      {tab !== "经验复核" && <div className="rs-choices">
        <select aria-label="复盘截止章节" value={through} onChange={e => setThrough(e.target.value)}>
          <option value="">最新归档</option>
          {Array.from({length:last},(_,i) => <option key={i} value={last-i}>截至第 {last-i} 章</option>)}
        </select>
        <button onClick={() => setRefresh(r=>r+1)}>刷新</button>
      </div>}
    </div>
    {tab === "经验复核" ? <LessonReview book={book} /> : error ? <p role="alert">{error}</p> :
      !data || data.through !== Number(through || last) ? <p role="status">正在核对章节…</p> :
      tab === "节奏" ? <Rhythm data={data} book={book}/> : <Agency data={data} book={book}/>}
  </div>;
}
