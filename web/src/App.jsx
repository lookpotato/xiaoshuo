import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import Guide from "./components/Guide";
import SettingsWorkspace from "./components/SettingsWorkspace";
import ReaderFeedbackWorkspace from "./components/ReaderFeedbackWorkspace";
import HumanDraftWorkspace from "./components/HumanDraftWorkspace";
import ReviewStudio from './components/ReviewStudio';
import BlindReading from "./components/BlindReading";
import StoryThreads from "./components/StoryThreads";
import OverviewHandoffWorkspace from "./components/OverviewHandoffWorkspace";

const statusLabel = (status, result) => ({
  running: "运行中", queued: "排队中", finished: result === "success" ? "已完成" : "已结束",
  success: "已完成", failed: "失败", cancelled: "已停止", blocked: "需处理",
}[status] || status || "未知");

import StoryDesk from "./components/StoryDesk";
import Compose from "./components/Compose";

const pages = {
  workbench:["创作","M4 20l5-1 12-12-4-4L5 15z M14 6l4 4 M12 20h9"],
  chapters:["章节","M4 5h16v15H4z M8 3v18 M11 9h6 M11 13h5"],
  "book-settings":["小说资料","M3 6h7l2 2h9v12H3z M3 6V4h7l2 2h8v2"],
  "review-studio":["数据与反馈","M4 4v16h16 M8 16v-5 M13 16V6 M18 16V9"],
  "system-settings":["设置","M4 8h5m4 0h7M4 16h9m4 0h3M9 6h4v4H9zM13 14h4v4h-4z"]
};
const groups = {"book-options":"book-settings","overview-handoff":"workbench", "story-threads":"book-settings", "blind-reading":"chapters", "chapter-analysis":"review-studio", "reader-feedback":"review-studio", "human-draft":"system-settings", tasks:"system-settings"};

function Sidebar({books, selected, onSelect, view, onView}){
  const current = groups[view] || view;
  return <aside className="rail">
    <div className="signature"><span>番</span>小说工作台</div>
    <select aria-label="切换小说" value={selected} onChange={e=>onSelect(e.target.value)}>
      {books.map(b=><option value={b.id} key={b.id}>{b.title}</option>)}
    </select>
    <nav aria-label="主导航">{Object.entries(pages).map(([id,[label,path]])=>
      <button key={id} aria-current={current===id?"page":undefined} onClick={()=>onView(id)}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={path}/></svg>{label}
      </button>)}</nav>
  </aside>;
}

function Library({book, onOpen, onDelete, navigate, recent=false, children}){
  const [query,setQuery] = useState("");
  const [ascending,sort] = useState(false);
  const rows = book.chapters.filter(c=>("第"+c.number+"章"+c.title).includes(query.trim().replace(/\s/g,"")));
  if(ascending)rows.reverse();
  return <section className="library">
    <header><h2>{recent?"最近章节":"章节目录"}</h2>
    {recent ? <button className="link" onClick={()=>navigate("chapters")}>查看全部 →</button> :
    <><input type="search" placeholder="搜索章号或标题" aria-label="搜索章号或标题" value={query} onChange={e=>setQuery(e.target.value)}/>
    <button className="link" onClick={()=>sort(!ascending)}>{ascending?"正序 ↑":"倒序 ↓"}</button></>}</header>
    {!rows.length && <p className="hint">{query?"未找到对应章节":"还没有归档章节"}</p>}
    {(recent ? rows.slice(0,3):rows).map(c=><div className="shelf-row" key={c.filename}>
      <button onClick={()=>onOpen(book.id,c.number)}><small>第 {c.number} 章</small><strong>{c.title}</strong>
      <small>{c.hanzi?.toLocaleString()} 字</small><span>›</span></button>
      {!recent && <details><summary aria-label={"第"+c.number+"章更多操作"}>•••</summary>
      <div><button onClick={()=>navigate("reader-feedback",c.number)}>修改与历史版本</button>
      <button onClick={()=>navigate("blind-reading",c.number)}>双稿盲读</button>
      <button className="danger" onClick={()=>onDelete(book,c)}>从本章起删除</button></div></details>}
    </div>)}
    {children}
  </section>;
}

function CreatePanel({ books, selectedBookId, generationVersion, onNotice, onRefresh, onRunStarted }) {
  const [count, setCount] = useState(1);
  const [scope, setScope] = useState(selectedBookId);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  useEffect(() => setScope(selectedBookId), [selectedBookId]);

  async function start() {
    if (busy) return;
    setBusy(true); setFeedback("正在创建后台任务……");
    try {
      const result = await api("/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ book_id: scope, count, sync_git: false, publish_fanqie: false }) });
      setFeedback(`已启动：${result.run.label}`); onNotice("自动生成已启动，可在任务记录中查看进度"); onRunStarted(result.run); onRefresh();
    } catch (error) { setFeedback(error.message); onNotice(error.message); }
    finally { setBusy(false); }
  }

  return <article className="panel action-panel">
    <div className="panel-head"><div><p className="eyebrow">CREATE</p><h2>章节生成</h2></div><span className="local-badge">当前 {generationVersion.toUpperCase()}</span></div>
    <p className="panel-copy">从系统设置选择生成版本；本次按当前版本写作并归档章节。</p>
    <div className="run-controls">
      <label>本次章数<div className="stepper"><button aria-label="减少章数" onClick={() => setCount(Math.max(1, count - 1))}>−</button><input aria-label="本次章数" type="number" min="1" max="20" value={count} onChange={(e) => setCount(Math.max(1, Math.min(20, Number(e.target.value) || 1)))} /><button aria-label="增加章数" onClick={() => setCount(Math.min(20, count + 1))}>＋</button></div></label>
      <label>执行范围<select aria-label="执行范围" value={scope} onChange={(e) => setScope(e.target.value)}>{books.map((book) => <option key={book.id} value={book.id}>{book.title}</option>)}<option value="all">全部作品（各自生成）</option></select></label>
    </div>
    <div className="delivery-options">
      <div className="delivery-option selected">
        <span><strong>本地归档</strong><small>当前生成版本：{generationVersion.toUpperCase()}</small></span>
        <span aria-label="已选择">✓</span>
      </div>
    </div>
    <div className="run-summary"><span>本批结果</span><strong>本地归档 {count} 章</strong></div>
    <button className="button primary" disabled={busy} onClick={start}><span>{busy ? "正在生成" : "启动生成"}</span><b>→</b></button>
    <p className="feedback">{feedback}</p>
  </article>;
}

function BatchRewritePanel({ book, generationVersion, apiVersion, onNotice, onRefresh, onRunStarted }) {
  const available = book.chapters.filter((item) => item.number > (book.last_uploaded_chapter || 0) && item.number >= book.last_completed_chapter - 19).sort((a, b) => a.number - b.number);
  const [fromChapter, setFromChapter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selected = available.some((item) => String(item.number) === fromChapter) ? fromChapter : String(available[0]?.number || "");
  async function start() {
    if (!selected || busy) return;
    const from = Number(selected);
    if (!window.confirm(`按当前 V3 流水线重写《${book.title}》第 ${from}—${book.last_completed_chapter} 章？\n\n每章会参考原文，按顺序重写。全部通过后才替换本地归档；旧稿保留备份。不会上传番茄。`)) return;
    setBusy(true);
    setError("");
    try {
      const result = await api("/api/chapter/batch-rewrite", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ book_id: book.id, from_chapter: from }) });
      onRunStarted(result.run); onNotice("批量重写已启动，请在后端控制台查看进度"); onRefresh();
    } catch (nextError) { setError(nextError.message); onNotice(nextError.message); }
    finally { setBusy(false); }
  }
  return <article className="panel action-panel">
    <div className="panel-head"><div><p className="eyebrow">REWRITE</p><h2>批量重写</h2></div><span className="local-badge">V3</span></div>
    <p className="panel-copy">按最新流程从所选章节重写到当前最后一章。原文供参考，完成前不替换现有正文。</p>
    <div className="run-controls"><label>从第几章开始<select aria-label="批量重写起始章" value={selected} onChange={(event) => setFromChapter(event.target.value)}>{available.map((item) => <option key={item.number} value={item.number}>第 {item.number} 章 · {item.title}</option>)}</select></label></div>
    <div className="run-summary"><span>本批范围</span><strong>{selected ? `第 ${selected}—${book.last_completed_chapter} 章` : "暂无可重写章节"}</strong></div>
    <button className="button primary" disabled={busy || !selected || generationVersion !== "v3" || apiVersion < 7} onClick={start}>{busy ? "正在启动" : "启动批量重写"}</button>
    {generationVersion !== "v3" && <p className="feedback">请先在系统设置中选择 V3 流水线。</p>}
    {apiVersion < 7 && <p className="feedback">后台仍是旧版本，请重启 Python 工作台服务后再启动。</p>}
    {error && <p className="feedback" role="alert">启动失败：{error}</p>}
  </article>;
}

function Activity({ data, bookId, onResume, onResumeRewrite, onOpenLog, onCancel, selectedRunId }) {
  const jobs = data.jobs.filter((job) => job.book_id === bookId).slice(0, 5);
  return <article className="panel jobs-panel">
    <div className="panel-head"><div><p className="eyebrow">ACTIVITY</p><h2>任务进度</h2></div></div>
    <div className="run-list">{data.runs.length ? data.runs.slice(0, 4).map((run) => <div className={`activity ${run.id === selectedRunId ? "active-run" : ""}`} key={run.id}><div className="activity-top"><strong>{run.label}</strong><span className={`status ${run.status}`}>{statusLabel(run.status)}</span></div>{run.progress && <><div className="progress" aria-label={`批量重写进度 ${run.progress.completed}/${run.progress.total} 章`}><i style={{ width: `${run.progress.percent}%` }} /></div><p>已完成 {run.progress.completed}/{run.progress.total} 章 · {run.progress.current_chapter ? `正在第 ${run.progress.current_chapter} 章：${run.progress.stage}` : run.progress.stage}</p></>}<p>{run.started_at}{run.exit_code != null ? ` · 退出码 ${run.exit_code}` : ""}</p><button className="log-button" onClick={() => onOpenLog(run.id)}>在控制台查看</button>{run.status === "running" && <button className="resume" onClick={() => onCancel(run)}>停止任务</button>}{run.kind === "batch_rewrite" && run.status === "failed" && <button className="resume" onClick={() => onResumeRewrite(run.id)}>从失败章节续跑</button>}</div>) : <div className="empty">暂无网页启动记录</div>}</div>
    <div className="job-list">{jobs.map((job) => { const ratio = job.target ? Math.min(100, Math.round(job.completed / job.target * 100)) : 0; const resumable = ["failed", "partial", "blocked"].includes(job.result); const delivery = [job.options?.publish_fanqie && "番茄", job.options?.sync_git && "Git"].filter(Boolean).join(" + ") || "仅本地"; return <div className="activity" key={job.id}><div className="activity-top"><strong>{job.id}</strong><span className={`status ${job.result || job.status}`}>{statusLabel(job.status, job.result)}</span></div><div className="progress"><i style={{ width: `${ratio}%` }} /></div><p>{job.completed}/{job.target} 章 · {delivery}{job.message ? ` · ${job.message}` : ""}</p>{resumable && <button className="resume" onClick={() => onResume(job.id)}>按原配置续跑</button>}</div>; })}</div>
  </article>;
}

function BackendLog({ run, runs, onSelect, onCancel }) {
  const [log, setLog] = useState(null);
  const [error, setError] = useState("");
  const [tailLimit, setTailLimit] = useState(300);
  const outputRef = useRef(null);
  const loadLog = useCallback(async () => {
    if (!run) return;
    try {
      const next = await api(`/api/run-log?run_id=${encodeURIComponent(run.id)}&tail=${tailLimit}`);
      setLog(next); setError("");
    } catch (nextError) { setError(nextError.message); }
  }, [run?.id, tailLimit]);

  useEffect(() => {
    setLog(null); setError("");
    if (!run) return undefined;
    loadLog();
    const timer = window.setInterval(loadLog, run.status === "running" ? 2000 : 5000);
    return () => window.clearInterval(timer);
  }, [run?.id, run?.status, loadLog]);
  useEffect(() => {
    if (outputRef.current) outputRef.current.scrollTop = outputRef.current.scrollHeight;
  }, [log?.content]);

  return <article className="panel backend-log-panel" aria-label="后端实时控制台">
    <div className="panel-head"><div><p className="eyebrow">BACKEND CONSOLE</p><h2>后端实时控制台</h2></div><div className="log-actions">{run && <span className={`status ${run.status}`}>{statusLabel(run.status)}</span>}{run?.status === "running" && <button className="resume" onClick={() => onCancel(run)}>停止任务</button>}<label className="log-limit">显示行数<select aria-label="日志显示行数" value={tailLimit} onChange={(event) => setTailLimit(Number(event.target.value))}><option value="100">100 行</option><option value="300">300 行</option><option value="500">500 行</option></select></label><button className="resume" disabled={!run} onClick={loadLog}>立即刷新</button></div></div>
    {runs.length > 0 && <select className="run-selector" aria-label="选择后端运行记录" value={run?.id || ""} onChange={(event) => onSelect(event.target.value)}>{runs.map((item) => <option value={item.id} key={item.id}>{statusLabel(item.status)} · {item.label} · {item.id}</option>)}</select>}
    {run ? <>{run.progress && <div className="run-summary"><span>批量重写进度</span><strong>已完成 {run.progress.completed}/{run.progress.total} 章 · {run.progress.current_chapter ? `第 ${run.progress.current_chapter} 章 ${run.progress.stage}` : run.progress.stage}</strong></div>}<p className="log-caption">{run.label} · {run.id}{log?.truncated ? " · 仅显示末尾日志，不影响任务执行" : ""}{log?.content_hidden ? " · 正文已过滤" : ""} · 最多显示 500 行 / 256 KB</p>{log?.error_summary && <div className="log-error-summary"><strong>失败原因</strong><span>{log.error_summary}</span></div>}<pre className="backend-log" ref={outputRef}>{error || log?.content || "任务刚启动，等待后端输出……"}</pre></> : <div className="empty">启动任务后，这里会持续显示 Python 输出和错误信息</div>}
  </article>;
}

function ValidationPanel({ validation }) {
  return <article className="panel gate-panel"><div className="panel-head"><div><p className="eyebrow">QUALITY</p><h2>校验信息</h2></div></div><div className="gate-details">{validation.ok ? <div className="gate-ok">当前项目校验通过</div> : validation.errors.map((error, index) => <div className="gate-error" key={`${index}-${error}`}>{error}</div>)}</div></article>;
}

function ReaderDialog({chapter, onClose, navigate, book, onOpen}) {
  const ref = useRef(null);
  const [font,setFont] = useState(()=>{
    const saved=Number(localStorage.getItem("reader.font"));
    return saved>=14 && saved<=26 ? saved : 17;
  });
  const [focus,expand] = useState(false);
  const lines = chapter?.content.split(/\r?\n/) || [];
  const canStep = delta => book.chapters.some(c=>c.number===chapter?.number+delta);
  const step = delta => { if(canStep(delta))onOpen(book.id,chapter.number+delta); };
  function resize(size){
    localStorage.setItem("reader.font",String(size));
    setFont(size);
  }
  useEffect(()=>{
    const el=ref.current;
    if (!chapter) {
      if(el.open)el.close();
      expand(false);
      return;
    }
    if (!el.open)el.showModal();
    el.scrollTo(0,0);
  },[chapter]);
  return <dialog className={"reader-dialog"+(focus?" immersive":"")} ref={ref} aria-labelledby="reader-title"
    onCancel={onClose} onClick={event=>{if(event.target===ref.current)onClose()}}
    onKeyDown={e=>{
      if(e.shiftKey||e.ctrlKey||e.altKey||e.metaKey||e.repeat)return;
      if(e.key==="ArrowLeft")step(-1);
      if(e.key==="ArrowRight")step(1);
    }}>
    <div className="reader-head">
      <h2 id="reader-title">{lines[0]?.replace(/^#\s*/, "") || "章节"}</h2>
      <div className="read-options">
        <button className="link" aria-label="减小字号" disabled={font<=14} onClick={()=>resize(font-1)}>A−</button>
        <button className="link" aria-label="增大字号" disabled={font>=26} onClick={()=>resize(font+1)}>A＋</button>
        <button className="link" onClick={()=>expand(v=>!v)}>{focus?"退出专注":"专注阅读"}</button>
        <button className="icon-button" aria-label="关闭" onClick={onClose}>×</button>
      </div>
    </div>
    <article className="reader-content" style={{fontSize:font}}>
      {lines.slice(1).filter(line=>line.trim()).map((line,i)=><p key={i}>{line.replace(/^#+\s*/,"")}</p>)}
    </article>
    {chapter && <footer className="read-tools">
      <button className="link" disabled={!canStep(-1)} onClick={()=>step(-1)}>上一章</button>
      <button className="link" onClick={()=>navigate("reader-feedback",chapter.number)}>编辑与历史版本</button>
      <button className="link" disabled={!canStep(1)} onClick={()=>step(1)}>下一章</button>
    </footer>}
  </dialog>;
}

export default function App() {
  const [data, setData] = useState(null);
  const [selectedBookId, setSelectedBookId] = useState(null);
  const [chapter, setChapter] = useState(null);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [notice, setNotice] = useState("");
  const [view, setView] = useState("workbench");

  const loadOverview = useCallback(async (announce = false) => {
    try {
      const next = await api("/api/overview"); setData(next);
      setSelectedBookId((current) => current && next.books.some((book) => book.id === current) ? current : next.default_book_id || next.books[0]?.id);
      if (announce) setNotice("状态已刷新");
    } catch (error) { setNotice(error.message); }
  }, []);

  useEffect(() => { loadOverview(); const timer = window.setInterval(loadOverview, 5000); return () => window.clearInterval(timer); }, [loadOverview]);
  useEffect(() => { if (!notice) return undefined; const timer = window.setTimeout(() => setNotice(""), 3200); return () => window.clearTimeout(timer); }, [notice]);
  const book = useMemo(() => data?.books.find((item) => item.id === selectedBookId) || data?.books[0], [data, selectedBookId]);
  useEffect(() => {
    if (!data?.runs.length) return;
    setSelectedRunId((current) => data.runs.some((run) => run.id === current) ? current : data.runs[0].id);
  }, [data?.runs]);
  const selectedRun = useMemo(() => data?.runs.find((run) => run.id === selectedRunId) || data?.runs[0], [data, selectedRunId]);
  const openLog = useCallback((runId) => { setSelectedRunId(runId); }, []);
  async function cancelRun(run) {
    if (!window.confirm(`停止“${run.label}”？正在执行的子进程也会关闭。`)) return;
    try {
      await api("/api/run/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: run.id }) });
      setNotice("任务已停止");
      await loadOverview();
    } catch (error) { setNotice(error.message); }
  }

  const readToken=useRef(0);
  async function openChapter(bookId,number){
    const token=++readToken.current;
    try {
      const next=await api("/api/chapter?"+new URLSearchParams({book_id:bookId,number}));
      if(token===readToken.current)setChapter(next);
    } catch(error){if(token===readToken.current)setNotice(error.message)}
  }
  function closeChapter(){readToken.current++;setChapter(null);}
  async function deleteChapterTail(targetBook, targetChapter) {
    const affected = targetBook.chapters.filter((item) => item.number >= targetChapter.number).sort((a, b) => a.number - b.number);
    const range = affected.length > 1 ? `第 ${affected[0].number}—${affected[affected.length - 1].number} 章` : `第 ${targetChapter.number} 章`;
    if (!window.confirm(`确定删除《${targetBook.title}》${range}吗？\n\n相关正文、草稿、审稿与人物线会移入可恢复的回收目录；下一次生成将从第 ${targetChapter.number} 章开始。`)) return;
    try {
      const result = await api("/api/chapter/delete-tail", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ book_id: targetBook.id, from_chapter: targetChapter.number, confirm_from_chapter: targetChapter.number }) });
      setChapter(null);
      await loadOverview();
      setNotice(`已删除第 ${result.deletion.deleted_chapters.join("、")} 章；下一章恢复为第 ${result.deletion.next_chapter_number} 章`);
    } catch (error) { setNotice(error.message); }
  }
  async function resume(jobId) { try { await api("/api/resume", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ job_id: jobId }) }); setNotice("续跑任务已启动"); loadOverview(); } catch (error) { setNotice(error.message); } }
  async function resumeRewrite(runId) { try { const result = await api("/api/chapter/batch-rewrite/resume", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: runId }) }); openLog(result.run.id); setNotice("批量重写已从失败章节续跑"); loadOverview(); } catch (error) { setNotice(error.message); } }

  const [target,setTarget] = useState(null);
  const [tools,toggleTools] = useState(false);
  const [details,showDetails] = useState(false);
  const [reload,bump] = useState(0);
  const unsaved = () => document.querySelector('[data-unsaved="true"]');
  useEffect(()=>{
    const onExit = event => {if(unsaved()){event.preventDefault();event.returnValue="";}};
    window.addEventListener("beforeunload",onExit);
    return ()=>window.removeEventListener("beforeunload",onExit);
  },[]);
  const navigate = (page, number=null, nextBook=null) => {
    if(unsaved() && !window.confirm("有修改尚未保存。确定离开并放弃修改吗？")) return;
    if(nextBook)setSelectedBookId(nextBook);
    closeChapter(); setView(page); setTarget(number); toggleTools(false); showDetails(false);
    window.scrollTo(0,0);
  };
  if (!data || !book) return <div className="loading-screen"><div className="brand-mark">番</div><p>{notice || "正在连接小说项目……"}</p><button className="link" onClick={()=>loadOverview()}>重新连接</button></div>;
  const active = data.runs.find(r=>r.status==="running");
  const page=groups[view] || view;
  const historyOnly = book.validation.errors.length>0 && book.validation.errors.every(e=>e.includes("无大纲读者验收"));
  const tabs = {
    chapters:[["chapters","目录"],["blind-reading","双稿盲读"]],
    "review-studio":[["review-studio","创作复盘"],["reader-feedback","读者反馈"],["chapter-analysis","章节分析"]],
    "book-settings":[["book-settings","作品与大纲"],["story-threads","人物与伏笔"],["book-options","高级设置"]],
    "system-settings":[["system-settings","系统设置"],["tasks","任务与日志"],["human-draft","手写接力 · 试验"]]
  }[page];
  const onRunStarted = run => {openLog(run.id);loadOverview();};
  const shared = {book, apiVersion:data.api_version || 0, onNotice:setNotice, onRunStarted};
  const total=book.chapters.reduce((n,c)=>n+(c.hanzi||0),0);
  const actions = {...shared,generationVersion:data.generation_version||"v3",onRefresh:loadOverview};
  const tasks = <><Activity data={data} bookId={book.id} onResume={resume} onResumeRewrite={resumeRewrite} onOpenLog={id=>{openLog(id);showDetails(true)}} onCancel={cancelRun} selectedRunId={selectedRunId} />
    <details className="fold" open={details} onToggle={e=>showDetails(e.currentTarget.open)}><summary>详细日志</summary>
    {details && <BackendLog run={selectedRun} runs={data.runs} onSelect={openLog} onCancel={cancelRun} />}</details>
    <ValidationPanel validation={book.validation}/></>;
  const library = {book,onOpen:openChapter,onDelete:deleteChapterTail,navigate};
  return <>
    <div className="desk"><Sidebar books={data.books} selected={book.id} view={view} onSelect={id=>navigate("workbench",null,id)} onView={navigate}/>
    <main className={"sheet "+(page==="workbench"?"writing":"")} key={book.id}>
      <header className="mast"><div><h1>{page==="workbench"?book.title:pages[page][0]}</h1>
        <p>{page!=="workbench" && book.title+"　"}已完成 {book.last_completed_chapter} 章{total>0 && "　·　"+total.toLocaleString()+" 字"}{page==="chapters" && "　·　"+(book.last_uploaded_chapter?"已上传至第 "+book.last_uploaded_chapter+" 章":"尚无上传记录")}</p></div>
        <div>{active && <button className="link live" onClick={()=>navigate("tasks")}>任务运行中</button>}
        <Guide/>
        <button type="button" title="刷新状态" aria-label="刷新状态" className="refresh" onClick={()=>{loadOverview(true);bump(n=>n+1)}}>↻</button></div>
      </header>
      {tabs && <nav className="subnav" aria-label="页面分类">{tabs.map(([id,label])=><button key={id} aria-current={view===id?"page":undefined} onClick={()=>navigate(id)}>{label}</button>)}</nav>}
      {view==="workbench" ? <>
        {!book.validation.ok && <details className={historyOnly?"past-checks":"warning"}><summary>{historyOnly?"历史章节有 "+book.validation.errors.length+" 项读者验收待核对":"作品资料有 "+book.validation.errors.length+" 项需要检查"}</summary>{book.validation.errors.map((e,i)=><p key={i}>{e}</p>)}</details>}
        <Compose key={book.next_chapter_number} reloadVersion={reload} book={book} version={shared.apiVersion} active={active} onStart={onRunStarted} onCancel={cancelRun} onNotice={setNotice} refresh={loadOverview} onTools={()=>navigate("overview-handoff")}/>
        <Library {...library} recent/>
        <details className="fold" open={tools} onToggle={e=>toggleTools(e.currentTarget.open)}><summary>更多创作选项</summary>
          {tools && <><div className="tool-links"><button className="link" onClick={()=>navigate("overview-handoff")}>写前总览与作者对话</button>
          <button className="link" onClick={()=>navigate("tasks")}>任务记录与日志</button></div>
          <details><summary>跳过人工确认，自动生成并归档</summary><CreatePanel {...actions} books={data.books} selectedBookId={book.id}/></details></>}
        </details>
      </> : view==="chapters" ? <Library {...library}><details className="fold"><summary>批量重写</summary><BatchRewritePanel {...actions}/></details></Library>
      : view==="tasks" ? <section className="task-page">{tasks}</section>
      : view==="overview-handoff" ? <><button className="link back" onClick={()=>navigate("workbench")}>← 返回创作与审阅</button><OverviewHandoffWorkspace {...shared}/></>
      : view==="review-studio" ? <ReviewStudio book={book}/>
      : view==="blind-reading" ? <BlindReading key={target} book={book} initialChapter={target}/>
      : view==="book-settings" ? <StoryDesk book={book} onNotice={setNotice} onSaved={loadOverview}/>
      : view==="story-threads" ? <StoryThreads book={book}/>
      : view==="reader-feedback" ? <ReaderFeedbackWorkspace key={target} {...shared} initialChapter={target}/>
      : (view==="human-draft" || view==="chapter-analysis") ? <HumanDraftWorkspace {...shared} mode={view==="chapter-analysis"?"analysis":"experiment"}/>
      : <SettingsWorkspace scope={view==="system-settings"?"system":"book"} books={data.books} bookId={book.id} onBookChange={setSelectedBookId} onNotice={setNotice} onSaved={()=>loadOverview()}/>}
    </main></div>
    <ReaderDialog chapter={chapter} onClose={closeChapter} navigate={navigate} book={book} onOpen={openChapter}/>
    <div className={`toast ${notice ? "show":""}`} role="status">{notice}</div>
  </>;
}
