import { useEffect, useState } from "react";
import { api } from "../api";
import "./BlindReading.css";

export default function BlindReading({ book, initialChapter }) {
  const last = Math.max(0, book.next_chapter_number - 1);
  const [chapter, setChapter] = useState(initialChapter || last);
  const [trial, setTrial] = useState(null);
  const [mode, setMode] = useState("");
  const [revision, setRevision] = useState(0);
  const [pair, setPair] = useState(null);
  const [ratings, setRatings] = useState({});
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api("/api/blind-reading/trial?" + new URLSearchParams({ book_id:book.id }), {signal:controller.signal})
      .then(result => {
        if (!controller.signal.aborted) {
          setTrial(result.number);
          if (!last && result.number) setChapter(result.number);
        }
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [book.id, last]);
  useEffect(() => {
    const controller = new AbortController();
    setPair(null); setRatings({}); setNote(""); setResult(null); setError("");
    if (!chapter) return undefined;
    api("/api/blind-reading?" + new URLSearchParams({ book_id: book.id, chapter, mode }),
      { signal: controller.signal }).then(value => {
        if (!controller.signal.aborted) setPair(value);
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [book.id, chapter, mode, revision]);

  async function submit(e) {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      const data = await api("/api/blind-reading/vote", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ book_id: book.id, chapter: pair.chapter, mode: pair.mode,
          token: pair.token, signature: pair.signature, ratings, note }),
      });
      setResult(data);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <div className="arc-page blind-page">
    <section className="panel arc-panel">
      <div className="panel-head">
        <div><p className="eyebrow">BLIND READING</p><h2>双稿盲读</h2></div>
        <div className="arc-filter">
          {(!!last || !!trial) && <select aria-label="试读章节" value={chapter} disabled={busy}
            onChange={e => { setChapter(Number(e.target.value)); setMode(""); }}>
            {trial && <option value={trial}>第 {trial} 章 · 未归档试稿</option>}
            {Array.from({ length: last }, (_, i) => <option key={i} value={last-i}>第 {last-i} 章</option>)}
          </select>}
          {!!pair?.options.length && <select aria-label="对照范围" disabled={busy} value={pair.mode}
            onChange={e => setMode(e.target.value)}>
            {pair.options.map(o => <option key={o.mode} value={o.mode}>{o.name}</option>)}
          </select>}
          <button type="button" disabled={busy} onClick={() => setRevision(r => r+1)}>重新抽签</button>
        </div>
      </div>
      <p className="arc-foot">同一章的两个版本随机排列。提交四项判断后揭晓出处。选择和备注仅保存在本机，不会改稿、发布或写入作者经验。切换章节或重新抽签会清空未提交的选择。</p>
      {!!trial && <p className="arc-foot">{chapter === trial ? "正在对照两份独立试稿，不会推进正式章节。" :
        "另有第 " + trial + " 章未归档试稿，可在上方切换。"}</p>}
      {!last && !trial ? <p>本书还没有归档章节。</p> : !pair && !error ? <p>正在准备两份稿件…</p> :
        pair && !pair.options.length ? <p>本章缺少可对照的不同版本，请选择其他章节。</p> : null}
      {!pair && error && <p role="alert">{error}</p>}
    </section>
    {pair?.token && <>
      <div className="blind-pair">
        {["A","B"].map(label => <article key={pair.token + label} className="panel arc-panel">
          <h3>版本 {label} {result && "· " + result.labels[label]}</h3>
          <div className="blind-copy" tabIndex={0}>{pair[label.toLowerCase()]}</div>
        </article>)}
      </div>
      <form className="panel arc-panel" onSubmit={submit}>
        {result ? <div role="status">
          <h3>已记录 · A 为{result.labels.A}，B 为{result.labels.B}</h3>
          <p>相同稿件共 {result.total} 次提交，包含重复试读。不同版本分开统计。</p>
          {pair.dimensions.map(d => <div key={d} className="blind-row">
            <strong>{d}</strong>
            <span>本次选{result.labels[ratings[d]]}</span>
            <span>{Object.entries(result.summary[d]).map(([k,v]) => k + " " + v).join(" · ")}</span>
          </div>)}
        </div> : <>
          <h3>哪一版读起来更好？</h3>
          {pair.dimensions.map(d => <div className="blind-row" key={d} role="group" aria-label={d}>
            <strong>{d}</strong>
            <div className="arc-filter">{["A","B","相当"].map(v =>
              <button key={v} type="button" disabled={busy} aria-pressed={ratings[d] === v}
                onClick={() => setRatings(old => ({ ...old, [d]: v }))}>{v}</button>)}</div>
          </div>)}
          <textarea placeholder="哪句话或哪个动作影响了你的判断？（选填）" disabled={busy}
            aria-label="试读备注" maxLength={1000} value={note} onChange={e => setNote(e.target.value)} />
          {error && <p role="alert">{error}</p>}
          <button className="blind-vote" type="submit" disabled={busy || pair.dimensions.some(d => !ratings[d])}>
            {busy ? "正在记录…" : "提交并揭晓"}</button>
        </>}
      </form>
    </>}
  </div>;
}
