import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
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

function Sidebar({ books, selected, onSelect, view, onView }) {
  return <aside className="sidebar">
    <div className="brand"><div className="brand-mark">番</div><div><strong>小说工作台</strong><span>REACT STUDIO</span></div></div>
    <nav className="section-nav"><button className={view === "workbench" ? "active" : ""} onClick={() => onView("workbench")}>创作工作台</button><button className={view === "overview-handoff" ? "active" : ""} onClick={() => onView("overview-handoff")}>写前总览接力</button><button className={view === "review-studio" ? "active" : ""} onClick={() => onView("review-studio")}>创作复盘</button><button className={view === "blind-reading" ? "active" : ""} onClick={() => onView("blind-reading")}>双稿盲读</button><button className={view === "story-threads" ? "active" : ""} onClick={() => onView("story-threads")}>人物与伏笔</button><button className={view === "chapter-analysis" ? "active" : ""} onClick={() => onView("chapter-analysis")}>章节分析</button><button className={view === "human-draft" ? "active" : ""} onClick={() => onView("human-draft")}>手写接力 · 试验</button><button className={view === "reader-feedback" ? "active" : ""} onClick={() => onView("reader-feedback")}>读者反馈</button><button className={view === "book-settings" ? "active" : ""} onClick={() => onView("book-settings")}>小说设置</button><button className={view === "system-settings" ? "active" : ""} onClick={() => onView("system-settings")}>系统设置</button></nav>
    <nav className="book-nav">{books.map((book) => <button className={`book-link ${book.id === selected ? "active" : ""}`} key={book.id} title={book.title} onClick={() => { onSelect(book.id); if (view === "system-settings") onView("book-settings"); }}><strong className="book-full-title">{book.title}</strong><strong className="book-abbr">{book.id === "cosmic-404" ? "404" : book.id.includes("old-object") ? "旧物" : "道友"}</strong><small>{book.author ? `作者 ${book.author.name} · ` : "未配置作者 · "}完成 {book.last_completed_chapter} 章</small></button>)}</nav>
    <div className="sidebar-foot"><span className="live-dot" /><div><strong>本地服务</strong><small>React 前端 · Python 后端</small></div></div>
  </aside>;
}

function Metrics({ book }) {
  const valid = book.validation.ok;
  return <section className="hero-grid">
    <article className="metric hero-metric"><span>已完成</span><strong>{String(book.last_completed_chapter).padStart(2, "0")}</strong><small>本地归档章节</small></article>
    <article className="metric"><span>下一章</span><strong>{String(book.next_chapter_number).padStart(2, "0")}</strong><small>{book.mode === "write_only" ? "仅本地创作" : "创作后处理发布"}</small></article>
    <article className="metric"><span>项目门禁</span><strong style={{ color: valid ? "var(--green)" : "var(--red)" }}>{valid ? "通过" : `${book.validation.errors.length} 项`}</strong><small>{valid ? "项目结构与门禁正常" : "需要处理后再运行"}</small></article>
    <article className="metric"><span>平台进度</span><strong>{String(book.last_uploaded_chapter || 0).padStart(2, "0")}</strong><small>最近上传章</small></article>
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
      setFeedback(`已启动：${result.run.label}`); onNotice("任务已启动，后端控制台已切换到本次运行"); onRunStarted(result.run); onRefresh();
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

function ChapterList({ book, onOpen, onDelete }) {
  return <article className="panel chapter-panel">
    <div className="panel-head"><div><p className="eyebrow">ARCHIVE</p><h2>章节归档</h2></div><span className="count-label">{book.chapter_count} 章</span></div>
    <p className="chapter-delete-note">删除某章时会同时移出该章及之后所有本地章节，内容进入可恢复的回收目录。</p>
    <div className="chapter-list">{book.chapters.length ? book.chapters.map((chapter) => <div className="chapter-row" key={chapter.number}><button className="chapter-open" onClick={() => onOpen(book.id, chapter.number)}><span className="chapter-number">{String(chapter.number).padStart(4, "0")}</span><span className="chapter-title">{chapter.title}</span><span className="chapter-arrow">↗</span></button><button className="chapter-delete" onClick={() => onDelete(book, chapter)} aria-label={`从第 ${chapter.number} 章起删除`}>删除</button></div>) : <div className="empty">还没有归档章节</div>}</div>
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

function ReaderDialog({ chapter, onClose }) {
  const ref = useRef(null);
  useEffect(() => { if (chapter && ref.current && !ref.current.open) ref.current.showModal(); if (!chapter && ref.current?.open) ref.current.close(); }, [chapter]);
  const lines = chapter?.content.split(/\r?\n/) || [];
  return <dialog className="reader-dialog" ref={ref} onClose={onClose} onClick={(event) => event.target === ref.current && onClose()}><div className="reader-head"><div><p className="eyebrow">CHAPTER READER</p><h2>{lines[0]?.replace(/^#\s*/, "") || "章节"}</h2></div><button className="icon-button" aria-label="关闭" onClick={onClose}>×</button></div><article className="reader-content">{lines.slice(1).filter((line) => line.trim()).map((line, index) => <p key={index}>{line.replace(/^#+\s*/, "")}</p>)}</article></dialog>;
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

  async function openChapter(bookId, number) { try { setChapter(await api(`/api/chapter?book_id=${encodeURIComponent(bookId)}&number=${number}`)); } catch (error) { setNotice(error.message); } }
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

  if (!data || !book) return <div className="loading-screen"><div className="brand-mark">番</div><p>正在连接小说项目……</p></div>;
  return <>
    <div className="noise" />
    <div className="shell"><Sidebar books={data.books} selected={book.id} onSelect={setSelectedBookId} view={view} onView={setView} /><main className="main">
      <header className="topbar"><div><p className="eyebrow">FANQIE NOVEL CONTROL</p><h1>{view === "system-settings" ? "番茄系统" : book.title}</h1></div><div className="top-actions"><button className="button ghost" onClick={() => loadOverview(true)}>刷新状态</button><span className="sync-time">更新 {new Date(data.generated_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span></div></header>
      {view === "review-studio" ? <ReviewStudio key={book.id} book={book} /> : view === "blind-reading" ? <BlindReading key={book.id} book={book} /> : view === "story-threads" ? <StoryThreads key={book.id} book={book} /> : view === "reader-feedback" ? <ReaderFeedbackWorkspace book={book} apiVersion={data.api_version || 0} onNotice={setNotice} /> : view === "overview-handoff" ? <OverviewHandoffWorkspace book={book} apiVersion={data.api_version || 0} onNotice={setNotice} onRunStarted={(run) => openLog(run.id)} /> : (view === "human-draft" || view === "chapter-analysis") ? <HumanDraftWorkspace book={book} apiVersion={data.api_version || 0} onNotice={setNotice} onRunStarted={(run) => openLog(run.id)} mode={view === "chapter-analysis" ? "analysis" : "experiment"} /> : view !== "workbench" ? <SettingsWorkspace scope={view === "system-settings" ? "system" : "book"} books={data.books} bookId={book.id} onBookChange={setSelectedBookId} onNotice={setNotice} onSaved={() => loadOverview()} /> : <>
      <Metrics book={book} />
      <section className="workspace-grid"><CreatePanel books={data.books} selectedBookId={book.id} generationVersion={data.generation_version || "v3"} onNotice={setNotice} onRefresh={loadOverview} onRunStarted={(run) => openLog(run.id)} /><BatchRewritePanel book={book} generationVersion={data.generation_version || "v3"} apiVersion={data.api_version || 0} onNotice={setNotice} onRefresh={loadOverview} onRunStarted={(run) => openLog(run.id)} /></section>
      <section className="workspace-grid"><article className="panel note-panel"><div className="panel-head"><div><p className="eyebrow">NEXT</p><h2>下一章接力点</h2></div></div><p className="next-notes">{book.notes_for_next_chapter || "暂无下一章备注。"}</p></article></section>
      <BackendLog run={selectedRun} runs={data.runs} onSelect={openLog} onCancel={cancelRun} />
      <section className="content-grid"><ChapterList book={book} onOpen={openChapter} onDelete={deleteChapterTail} /><div className="right-stack"><Activity data={data} bookId={book.id} onResume={resume} onResumeRewrite={resumeRewrite} onOpenLog={openLog} onCancel={cancelRun} selectedRunId={selectedRunId} /><ValidationPanel validation={book.validation} /></div></section>
      </>}
    </main></div>
    <ReaderDialog chapter={chapter} onClose={() => setChapter(null)} />
    <div className={`toast ${notice ? "show" : ""}`} role="status">{notice}</div>
  </>;
}
