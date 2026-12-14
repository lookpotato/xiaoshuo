import { useEffect, useRef, useState } from "react";
import { api } from "../api";

function RatingEditor({ book, rule, number, save, busy, onClose }) {
  const [source, setSource] = useState(null);
  const [error, setError] = useState("");
  const [rating, setRating] = useState("");
  const [quote, setQuote] = useState("");
  const [note, setNote] = useState("");
  const field = useRef(null);
  const record = rule.records.find(x => x.chapter === number);
  useEffect(() => {
    const controller = new AbortController();
    api("/api/review-source?" + new URLSearchParams({ book_id:book.id, chapter:number }), {signal:controller.signal})
      .then(r => {
        if (controller.signal.aborted) return;
        setSource(r);
        setRating(record?.human?.rating || "");
        setNote(record?.human?.note || "");
        setQuote(record?.human?.quote || record?.model?.quote || "");
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [book.id, number, record]);
  function copySelection() {
    const el = field.current;
    const text = el.value.slice(el.selectionStart, el.selectionEnd).trim();
    if (text.length < 6 || text.length > 240) {
      setError("请先在正文中划选 6 至 240 字。"); return;
    }
    setError(""); setQuote(text);
  }
  const ready = quote.trim().length >= 6 && quote.trim().length <= 240 && source?.body.includes(quote.trim());
  function submit(action) {
    save({ action, chapter:number, digest:source.digest, rating, quote, note }, true);
  }
  return <section className="rs-rating" aria-label="评价编辑">
    <div className="rs-head">
      <h3>第 {number} 章　{source?.title}</h3>
      <button disabled={busy} onClick={onClose}>关闭</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {source && <>
      <p className="rs-muted">从下方正文划选 6 至 240 字，也可直接粘贴原句。每条经验在同一章只保留一次当前评价。</p>
      <textarea ref={field} readOnly value={source.body} aria-label="当前章正文" rows={10} />
      <button type="button" onClick={copySelection}>使用选中原文</button>
      <textarea placeholder="对应原句" rows={3} aria-label="对应原句" maxLength={240} value={quote} onChange={e=>setQuote(e.target.value)} />
      {!!quote && !ready && <p role="alert">所选内容太短或与当前正文不符。</p>}
      <div className="rs-choices">{["有帮助","问题仍在","不适用"].map(value =>
        <button key={value} aria-pressed={value === rating} onClick={() => setRating(value)}>{value}</button>)}</div>
      <textarea rows={2} maxLength={500} aria-label="复核备注" placeholder="原因或适用边界（选填）" value={note} onChange={e=>setNote(e.target.value)} />
      <div className="rs-choices">
        <button className="rs-primary" disabled={busy || !rating || !ready} onClick={() => submit("rate")}>{record?.human ? "更新本章评价" : "记录本章评价"}</button>
        {record?.human && <button disabled={busy} onClick={() => submit("clear")}>撤销本章评价</button>}
      </div>
    </>}
  </section>;
}

function Rule({ rule, book, last, busy, decide }) {
  const [number, setNumber] = useState(last);
  const [editing, setEditing] = useState(false);
  function begin(n) { setNumber(n); setEditing(true); }
  async function save(payload, close = false) {
    if (await decide({ key:rule.key, ...payload }) && close) setEditing(false);
  }
  return <article className="panel rs-rule">
    <div className="rs-head">
      <p className="eyebrow">{rule.paused ? "已暂停场景推荐" : "本书经验"}　{rule.tags.join(" · ")}</p>
      <button disabled={busy || editing} onClick={() => save({action:rule.paused ? "resume" : "pause"})}>
        {rule.paused ? "恢复推荐" : "暂停推荐"}</button>
    </div>
    <h3>{rule.principle}</h3>
    <p><b>适用</b>　{rule.when}</p>
    {rule.avoid && <p><b>边界</b>　{rule.avoid}</p>}
    <div className="rs-totals">
      <span>归档推荐 {rule.recommended}</span><span>审稿举证 {rule.cited}</span>
      {Object.entries(rule.ratings).map(([k,v]) => <span key={k}>{k} {v}</span>)}
    </div>
    {!!last && <div className="rs-choices">
      <select aria-label="复核章节" disabled={busy || editing} value={number} onChange={e => setNumber(Number(e.target.value))}>
        {Array.from({length:last},(_,i)=><option key={i} value={last-i}>第 {last-i} 章</option>)}
      </select>
      <button disabled={editing || busy} onClick={() => begin(number)}>复核原文</button>
    </div>}
    {editing && <RatingEditor key={number} rule={rule} book={book} number={number} busy={busy} save={save} onClose={() => setEditing(false)}/>}
    {rule.records.map(record => <details className="rs-detail" key={record.chapter}>
      <summary>第 {record.chapter} 章 · {record.title}　{record.human?.rating || record.model?.finding || "仅推荐"}</summary>
      {record.model && <><p>审稿意见 · {record.model.finding}　{record.model.reason}</p>
        <blockquote>{record.model.quote}</blockquote></>}
      {record.human && <><p>人工复核 · {record.human.rating}　{record.human.note}</p>
        <blockquote>{record.human.quote}</blockquote></>}
      <button disabled={busy || editing} onClick={() => begin(record.chapter)}>查看与调整</button>
    </details>)}
  </article>;
}

export default function LessonReview({book}) {
  const [data, setData] = useState(null);
  const [query, search] = useState("");
  const [filter, setFilter] = useState("全部");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setData(null); setError(""); setNotice("");
    api("/api/lesson-review?" + new URLSearchParams({ book_id:book.id }), {signal:controller.signal})
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [book.id, reload]);
  async function decide(payload) {
    setBusy(true); setError(""); setNotice("");
    try {
      const updated = await api("/api/lesson-review/decide", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({ ...payload, book_id:book.id, revision:data.revision })
      });
      setData(updated); setNotice(({rate:"已保存人工复核",clear:"已撤销人工复核",pause:"已暂停场景推荐",resume:"已恢复场景推荐"})[payload.action]);
      return true;
    } catch(e) { setError(e.message); return false; }
    finally { setBusy(false); }
  }
  const items = data?.items || [];
  const visible = items.filter(r => [r.principle,r.when,r.avoid,...r.tags].some(t=>t.includes(query.trim()))
    && (filter === "全部" || (filter==="已暂停" && r.paused) || (filter==="已有记录" && r.records.length)
      || (filter==="问题仍在" && r.ratings["问题仍在"])));
  return <>
    <section className="panel">
      <h3>本书经验 · {items.length} 条</h3>
      <p>推荐次数只统计新版归档时选入的经验。审稿举证表示意见有对应原句，实际帮助由人工复核。可以直接评价旧章，旧章不会补记为曾经推荐。</p>
      <p className="rs-muted">评价和暂停偏好仅保存在本机。暂停后，新准备的场景材料将不再单独推荐该条，原有风格指南和已生成的运行包不变。</p>
      <div className="rs-choices">
        <input type="search" aria-label="检索本书经验" placeholder="输入关键词" value={query} onChange={e=>search(e.target.value)}/>
        <select value={filter} onChange={e=>setFilter(e.target.value)} aria-label="筛选经验">
          {["全部","已有记录","问题仍在","已暂停"].map(s=><option key={s}>{s}</option>)}</select>
        <button disabled={busy} onClick={()=>setReload(r=>r+1)}>刷新</button>
      </div>
      {data && !visible.length && <p>暂无匹配的经验。</p>}
    </section>
    {(error || notice) && <div className="rs-notice" role={error ? "alert" : "status"}>{error || notice}
      <button onClick={() => {setError("");setNotice("");}}>知道了</button></div>}
    {visible.map(rule => <Rule key={rule.key} rule={rule} book={book} last={data.last} busy={busy} decide={decide}/>)}
  </>;
}
