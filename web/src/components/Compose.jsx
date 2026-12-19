import Changes from "./Changes";
import Guide from "./Guide";
import { useState, useEffect, useRef } from "react";
import { api } from "../api";

const post = (path, body) => api("/api/overview-handoff/" + path, {
  method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)
});

const tasks = {prepare:"正在构思", preview:"正在生成正文", adjust:"正在修改正文", confirm:"正在归档",redraft:"正在重新生成正文",restore:"正在重新核验上一稿"};

function EditNotes({ edits, batch }) {
  if (!edits?.length && !batch) return null;
  return <details className="story-note">
    <summary>{batch ? "上章作者经验" : "本稿修改总结"} · {edits?.length || 0} 次修改{batch?.error || edits?.some(e=>e.error) ? " · 有待重试项" : ""}</summary>
    {edits?.map(({id,instruction,note,error})=><section key={id}>
      <p><strong>你的意见</strong>　{instruction}</p>
      {note ? <><p>{note.problem}　{note.reason}</p>
        <blockquote>{note.evidence}</blockquote>
        <p><strong>{note.scope} · {note.principle}</strong></p>
        <p>适用于{note.applies_when}。{note.avoid}</p></> :
        <p role="alert">总结失败，已保留原稿和意见。{!batch && "归档时会重试。"}{error}</p>}
    </section>)}
    {batch?.error ? <p role="alert">复盘失败，已保留改稿记录。{batch.error}</p> : batch &&
      <p>上章保留 {batch.accepted} 条候选经验。{batch.reviewed ? `已复盘 ${batch.reviewed} 章，新增 ${batch.added.length} 条本书规则。` : `已积累 ${batch.count} / ${batch.target} 章。`}</p>}
    {batch?.added?.map(r=><p key={r.principle}>{r.principle}　{r.applies_when}　{r.avoid}（第 {r.chapters.join("、")} 章）</p>)}
  </details>;
}

export default function Compose({ reloadVersion, book, version, active, onStart, onCancel, onTools, onNotice, refresh }) {
  const chapter = book.next_chapter_number;
  const outline = book.next_outline;
  const summary = outline?.note?.slice(0,90) || "";
  const stop = summary.lastIndexOf("。");
  const teaser = stop>30 ? summary.slice(0,stop+1) : summary+"…";
  const [showOutline,toggleOutline]=useState(false);
  const key = book.id + "/" + chapter;
  const [workspace, setWorkspace] = useState(null);
  const [busy,setBusy] = useState("");
  const [request,setRequest] = useState(() => sessionStorage.getItem("request/"+key) || "");
  const [text,setText] = useState("");
  const [advice,setAdvice] = useState("");
  const [quote,setQuote] = useState("");
  const [failure,setFailure] = useState("");
  const [editing,setEditing] = useState(false);
  const [earlier,setEarlier] = useState(null);
  const [retry,reload] = useState(0);
  const reading = useRef(null);
  const preview = workspace?.preview;
  const pending = workspace?.status === "pending";
  const drafting = active?.kind?.startsWith("overview_");
  const dirty = pending && text !== workspace.overview;
  const current = useRef(null);
  const [job,setJob] = useState(null);
  const task = job || active;
  const stopped = workspace?.status === "expanding" && !task;
  const locked = !!task || !!busy;
  const draftKey = "plan/" + key + "/" + workspace?.revision;
  const visibleDraft = useRef(null);
  visibleDraft.current = dirty ? {revision:workspace.revision,text} : null;
  const lastPreview = useRef(null);

  useEffect(() => {
    let alive = true, loading=false;
    async function fetchChapter() {
      if(loading)return;
      loading=true;
      try {
        const result = await api("/api/overview-handoff?" + new URLSearchParams({book_id:book.id, chapter}));
        if (!alive) return;
        if(lastPreview.current && result.preview?.digest!==lastPreview.current){
          setQuote("");setAdvice("");setEditing(false);
        }
        lastPreview.current=result.preview?.digest;
        setWorkspace(result);
        if (current.current !== result.revision) {
          if(visibleDraft.current && visibleDraft.current.revision!==result.revision){
            setEarlier(visibleDraft.current.text);
          }
          current.current = result.revision;
          setText(sessionStorage.getItem("plan/" + key + "/" + result.revision) ?? result.overview ?? "");
        }
      } catch (e) { if(alive) setFailure(e.message); }
      finally {loading=false;}
    }
    fetchChapter();
    const t = drafting || job ? setInterval(fetchChapter,3500) : null;
    return () => { alive = false; clearInterval(t); };
  },[key, retry, drafting,job?.id,reloadVersion]);

  useEffect(() => {
    if (!job) return;
    let alive = true;
    const timer = setInterval(async () => {
      try {
        const response = await api("/api/runs");
        const now = response.runs.find(r => r.id === job.id);
        if (!alive || now?.status === "running") return;
        if (!now) {setJob(null);refresh();reload(n=>n+1);return;}
        clearInterval(timer);
        if(now.status !== "success") {
          const log = await api("/api/run-log?run_id="+encodeURIComponent(job.id)+"&tail=100");
          if (alive) setFailure(log.error_summary || "任务未完成，可在任务记录中查看详情。");
        } else {
          setAdvice(""); setQuote(""); setEditing(false);
          if(job.kind === "overview_prepare") sessionStorage.removeItem("request/"+key);
          onNotice(job.kind === "overview_confirm" ? "已确认归档" : "已完成，请审阅");
        }
        setJob(null); reload(n => n+1); refresh();
      } catch (e) { if (alive) { setFailure(e.message); setJob(null); reload(n => n+1); } }
    },2200);
    return () => { alive=false; clearInterval(timer); };
  },[job?.id]);

  async function start(action) {
    if (locked) return;
    if (action === "prepare" && pending && !window.confirm("重新准备将保留上次保存的构思。未保存的修改请先复制。继续吗？")) return;
    if (action==="redraft" && !window.confirm("按当前构思重新生成正文？当前稿会留作对照，完成后仍需确认归档。"))return;
    if (action==="restore" && !window.confirm("重新审读上一稿？审读完成后请再次核对正文。"))return;
    setBusy(action); setFailure("");
    try {
      const params = {book_id:book.id,chapter, revision:workspace.revision};
      if ((action === "preview" || action === "save") && dirty) {
        const saved = await post("save",{...params,content:text});
        sessionStorage.removeItem(draftKey);
        params.revision = saved.revision; current.current=saved.revision;
        setWorkspace(old=>({...old,...saved,overview:text,preview:null}));
      }
      if(action==="save"){onNotice("构思已保存");return;}
      if(action==="prepare") params.request=request;
      if(["confirm","adjust","redraft","restore"].includes(action)) params.digest=preview.digest;
      if(action==="adjust") params.question=(quote ? "只修改选中片段「"+quote+"」。" : "") + advice.trim();
      const result = await post(action,params);
      setJob(result.run); onStart(result.run);
    } catch(e) { setFailure(e.message); } finally { setBusy(""); }
  }

  function selectText(){
    const selection=window.getSelection();
    if(!selection?.rangeCount || !reading.current?.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
    const selected=selection.toString().trim();
    if(selected.length>800) return onNotice("请选取 800 字以内的片段");
    if(selected) setQuote(selected);
  }

  const stage = preview && !editing ? 3 : (drafting || job) && ["overview_adjust","overview_preview","overview_restore","overview_redraft"].includes(task?.kind) ? 2 : 1;
  const initial=workspace?.status==="none";
  return <section className="compose" data-unsaved={advice.trim()?"true":undefined}>
    <header className="compose-head"><h2>第 {chapter} 章{outline?.title && <span className="next-title">　{outline.title}</span>}</h2>
      <ol aria-label="创作步骤">{["构思","写作","审阅"].map((label,i)=><li key={label} className={i+1===stage?"here":i+1<stage?"done":""}><span>{i+1<stage?"✓":i+1}</span>{label}</li>)}</ol>
    </header>
    {failure && <p className="warning" role="alert">{failure} <button className="link" onClick={()=>{setFailure("");reload(n=>n+1)}}>重新读取</button></p>}
    {version<18 && <p className="warning">请重启工作台服务以启用审阅后归档。</p>}
    {!workspace && !failure && <p>正在读取本章…</p>}
    {locked && <div className="in-progress" role="status"><div><strong>{tasks[task?.kind?.replace("overview_","") || busy] || task?.label || "正在保存"}</strong>
      <p>{(drafting || job) && workspace?.status==="expanding" ? workspace.progress?.stage : "任务在后台运行，可离开本页。"}</p></div>
      {task && <button className="link" onClick={()=>onCancel(task)}>停止任务</button>}</div>}
    {!locked && workspace && <>
      <EditNotes edits={workspace.last_report?.edits} batch={workspace.last_report?.craft}/>
      {earlier!=null && <details className="story-note"><summary>构思版本已更新 · 查看本页未保存的旧文字</summary>
        <p>{earlier}</p><button className="link" onClick={()=>setEarlier(null)}>关闭对照</button></details>}
      {workspace.plan_stale ? <div className="warning">写前资料已变化，请重新构思。<button className="link" onClick={()=>start("prepare")}>重新准备</button></div> :
      stopped ? <div className="warning">上次写作中断。<button className="link" onClick={()=>start("preview")}>恢复写作</button></div> :
      initial ? <>
        {outline?.note && <div className="plan-hint"><p>{showOutline ? outline.note : outline.note.length>90 ? teaser : outline.note}</p>
          {outline.note.length>90 && <button className="link" aria-expanded={showOutline} onClick={()=>toggleOutline(!showOutline)}>{showOutline?"收起大纲":"展开本章大纲"}</button>}</div>}
        {book.notes_for_next_chapter && <details className="story-note"><summary>上章留下的线索</summary><p>{book.notes_for_next_chapter}</p></details>}
        <label className="write-label">本章想怎么写？（选填）<textarea maxLength={2000} rows="3" value={request} placeholder="可以留空。比如：让主角听见敲门声，先别开门，结尾再揭晓是谁。"
          onChange={e=>{setRequest(e.target.value);sessionStorage.setItem("request/"+key,e.target.value)}}/></label>
        <footer><span>这一步只生成剧情安排，你改好后再写正文。 <Guide label="看填写示例"/></span><button className="solid" disabled={version<18} onClick={()=>start("prepare")}>开始构思 <b>→</b></button></footer>
      </> : preview && !editing ? <>
        {preview.previous && <Changes before={preview.previous} after={preview.content}>
          <button className="link" disabled={!!advice.trim()} onClick={()=>start("restore")}>恢复上一稿并重新审读</button>
        </Changes>}
        <div className="paper" ref={reading} onMouseUp={selectText} onTouchEnd={selectText} onKeyUp={selectText}>{preview.content.split(/\r?\n/).filter(s=>s.trim()).map((s,i)=>i?<p key={i}>{s}</p>:<h3 key={i}>{s.replace(/^#\s*/,"")}</h3>)}</div>
        <EditNotes edits={preview.edits}/>
        <div className="revision-box">
        {quote && <blockquote>{quote} <button className="link" onClick={()=>setQuote("")}>取消选段</button></blockquote>}
        <textarea aria-label="修改意见" rows="2" value={advice} maxLength={1100} placeholder="可以选中一段正文，再告诉我怎么改。" onChange={e=>setAdvice(e.target.value)}/>
        <footer><button className="link" disabled={!!advice.trim()} onClick={()=>setEditing(true)}>回看构思</button>
          <button className="link" disabled={!!advice.trim()} onClick={()=>start("redraft")}>重新生成</button>
          <button className="link" disabled={!advice.trim()} onClick={()=>start("adjust")}>按意见修改</button>
          <button className="solid" disabled={!!advice.trim() || version<18} onClick={()=>start("confirm")}>确认归档</button></footer>
        </div>
      </> : pending && <>
        {workspace.progress?.stage?.includes("失败") && <p className="warning">{workspace.progress.stage}</p>}
        {workspace.previous_overview && <details className="story-note"><summary>上一版构思</summary><p>{workspace.previous_overview}</p></details>}
        <label className="write-label">本章构思 · 可直接修改<textarea value={text} rows="12" onChange={e=>{setText(e.target.value);sessionStorage.setItem(draftKey,e.target.value)}}/></label>
        <footer>
          {preview && !dirty && <button className="solid" onClick={()=>setEditing(false)}>返回正文</button>}
          {dirty && <button className="link" onClick={()=>start("save")}>保存构思</button>}
          {!dirty && <button className="link" onClick={onTools}>讨论构思与查看细节</button>}
          {(!preview || dirty) && <button className="solid" disabled={version<18} onClick={()=>start("preview")}>确认并生成正文</button>}
        </footer>
      </>}
    </>}
  </section>;
}
