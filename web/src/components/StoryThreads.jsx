import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import "./StoryThreads.css";

function Highlight({ text, term }) {
  if (!term) return text;
  return text.split(term).map((part, i) => <span key={i}>{i > 0 && <mark>{term}</mark>}{part}</span>);
}

function ChapterText({ book, number, term }) {
  const [content, setContent] = useState("");
  const prose = useRef(null);
  useEffect(() => {
    const first = prose.current?.querySelector("mark");
    if (first) prose.current.scrollTop = first.getBoundingClientRect().top - prose.current.getBoundingClientRect().top + prose.current.scrollTop - 80;
  }, [content, term]);
  useEffect(() => {
    let live = true;
    api("/api/chapter?" + new URLSearchParams({ book_id: book.id, number }))
      .then(r => { if (live) setContent(r.content); })
      .catch(e => { if (live) setContent(e.message); });
    return () => { live = false; };
  }, [book.id, number]);
  return <div className="arc-prose" ref={prose} tabIndex={0}><Highlight text={content || "读取中…"} term={term} /></div>;
}

function Excerpt({ number, book, term, children }) {
  const [open, setOpen] = useState(false);
  return <div>
    <button type="button" className="arc-source" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? "收起正文" : children}
    </button>
    {open && <ChapterText book={book} number={number} term={term} />}
  </div>;
}

export default function StoryThreads({ book }) {
  const [through, setThrough] = useState("");
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("全部");
  const [status, setStatus] = useState("全部");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const last = Math.max(0, book.next_chapter_number - 1);
  const params = new URLSearchParams({ book_id: book.id, through, q: query }).toString();
  useEffect(() => {
    const controller = new AbortController();
    setResult(null);
    setError("");
    api("/api/story-threads?" + params, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ data, params }); })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [params, refresh, last]);
  const data = result?.params === params ? result.data : null;
  const arcs = data?.arcs || [];
  const visible = arcs.filter(arc => {
    const end = arc.at(-1);
    return (kind === "全部" || end.kind === kind)
      && (status === "全部" || (status === "已兑现") === (end.status === "兑现"))
      && (!query || arc.some(e => [e.thread, e.quote, e.change, ...e.people].some(t => t.includes(query))));
  });
  const open = arcs.filter(a => a.at(-1).status !== "兑现").length;
  const select = value => { setQuery(value.trim()); setDraft(value.trim()); setKind("全部"); setStatus("全部"); };
  return <section className="arc-page">
    <div className="panel arc-panel">
      <div className="panel-head">
        <div><p className="eyebrow">STORY THREADS</p><h2>人物与伏笔</h2></div>
        <label>读到 <select aria-label="查看截止章节" value={through} onChange={e => setThrough(e.target.value)}>
          <option value="">最新归档</option>
          {Array.from({ length: last }, (_, i) => <option key={i} value={last-i}>第 {last-i} 章</option>)}
        </select></label>
      </div>
      <form className="arc-search" onSubmit={e => { e.preventDefault(); select(draft); }}>
        <input type="search" maxLength={64} aria-label="检索故事线与正文" placeholder="搜人物、物件或一段原话" value={draft} onChange={e => setDraft(e.target.value)} />
        <button type="submit">查找</button>
        <button type="button" onClick={() => { select(""); setThrough(""); setRefresh(v => v+1); }}>重置</button>
      </form>
      {!!data?.people.length && <div className="arc-tags">
        {data.people.map(p => <button type="button" key={p} aria-pressed={p === query}
          onClick={() => select(p === query ? "" : p)}>{p}</button>)}
      </div>}
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">正在核对正文版本…</p>}
      {data && <p className="arc-foot" role="status">截至第 {data.through} 章，{data.linked} 章有记录 · {open} 条未结 · {arcs.length - open} 条已兑现。参与事件不代表知晓全部内情。</p>}
      {!!data?.warnings.length && <details className="arc-warning"><summary>有 {data.warnings.length} 章需复核，已排除失效记录</summary>
        {data.warnings.map(w => <p key={w}>{w}</p>)}</details>}
    </div>
    {data && <div className="arc-layout">
      <div className="panel arc-panel">
        <div className="panel-head"><h3>故事线 · {visible.length}</h3>
          <div className="arc-filter">
            <select aria-label="故事线类型" value={kind} onChange={e => setKind(e.target.value)}>
              {["全部", "伏笔", "承诺", "关系", "认知"].map(k => <option key={k} value={k}>{k === "全部" ? "全部类型" : k}</option>)}
            </select>
            <select aria-label="兑现状态" value={status} onChange={e => setStatus(e.target.value)}>
              {["全部", "未结", "已兑现"].map(s => <option value={s} key={s}>{s === "全部" ? "全部状态" : s}</option>)}
            </select>
          </div>
        </div>
        {!visible.length && <p>当前条件下没有故事线。可以直接搜索已归档正文。</p>}
        {visible.map(arc => {
          const lastEvent = arc.at(-1);
          return <details className="arc-item" key={lastEvent.thread}>
            <summary><span className="arc-kind">{lastEvent.kind}</span><b>{lastEvent.thread}</b>
              <small>第 {lastEvent.chapter} 章 · {lastEvent.status} · {arc.length} 条记录</small></summary>
            <ol>{arc.map(e => <li key={e.chapter}>
              <strong>第 {e.chapter} 章 · {e.status}</strong> <span>{e.people.join("、")}</span>
              <p>{e.change}</p><blockquote><Highlight text={e.quote} term={query} /></blockquote>
              <Excerpt book={book} number={e.chapter} term={e.quote}>查看本章正文</Excerpt>
            </li>)}</ol>
          </details>;
        })}
      </div>
      <aside className="panel arc-panel">
        {query ? <>
          <h3>正文出现「{query}」的章节</h3>
          <p className="arc-foot">共 {data.matched_chapters} 章，最多展示最近 30 章。逐字检索，未合并别名。</p>
          {data.matches.map(m => <div className="arc-hit" key={m.chapter + m.title}>
            <strong>第 {m.chapter} 章 · {m.title}</strong>
            <p><Highlight text={m.excerpt} term={query} /></p>
            <Excerpt book={book} number={m.chapter} term={query}>查看正文 · {m.count} 处</Excerpt>
          </div>)}
        </> : <>
          <h3>较早留下的线索</h3>
          <p className="arc-foot">按最后一次记录排序。间隔只供查证，不要求下一章立即解决。</p>
          {arcs.filter(a => a.at(-1).status !== "兑现").reverse().slice(0,5).map(a => {
            const e = a.at(-1);
            return <div key={e.thread} className="arc-hit">
              <strong>{e.thread}</strong><p>距最近一次记录 {data.through - e.chapter} 章</p>
              <p>{e.change}</p>
              <button className="arc-source" onClick={() => select(e.thread)}>单独查看</button>
            </div>;
          })}
          {!open && <p>暂无未结记录。</p>}
        </>}
      </aside>
    </div>}
  </section>;
}
