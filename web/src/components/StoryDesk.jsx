import {useEffect, useState, useRef} from "react";
import {api} from "../api";

export default function StoryDesk({book,onNotice,onSaved}) {
  const [docs,setDocs]=useState([]);
  const [id,select]=useState("outline.md");
  const [drafts,update]=useState({});
  const [busy,setBusy]=useState(false);
  const [error,warn]=useState("");
  const [reload,retry]=useState(0);
  const [focus,focusMode]=useState(false);
  const area=useRef(null);
  const doc=docs.find(d=>d.id===id);
  const text=drafts[id] ?? doc?.content ?? "";
  const changes=docs.filter(d=>drafts[d.id]!=null && drafts[d.id]!==d.content);

  useEffect(()=>{
    const abort=new AbortController();
    warn("");
    api("/api/story-documents?book_id="+encodeURIComponent(book.id),{signal:abort.signal})
      .then(r=>{if(!abort.signal.aborted)setDocs(r.documents)})
      .catch(e=>{if(!abort.signal.aborted)warn(e.message)});
    return ()=>abort.abort();
  },[book.id,reload]);

  useEffect(()=>{
    const escape=e=>{if(e.key==="Escape")focusMode(false)};
    window.addEventListener("keydown",escape);
    return ()=>window.removeEventListener("keydown",escape);
  },[]);

  async function save(){
    if(!doc || busy || text===doc.content)return;
    setBusy(true);warn("");
    try {
      const result=await api("/api/story-documents",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({book_id:book.id,id,revision:doc.revision,content:text})});
      setDocs(list=>list.map(d=>d.id===id?result.document:d));
      update(prev=>({...prev,[id]:result.document.content}));
      onNotice(doc.title+"已保存"); onSaved();
    }catch(e){warn(e.message)}finally{setBusy(false)}
  }
  function jump(event){
    const at=Number(event.target.value);
    const editor=area.current;
    editor.focus();
    editor.setSelectionRange(at,at);
    const copy=editor.cloneNode();
    Object.assign(copy.style,{position:"absolute",width:editor.offsetWidth+"px",height:"0",minHeight:"0",visibility:"hidden"});
    editor.parentElement.appendChild(copy);
    copy.value=text.slice(0,at);
    editor.scrollTop=Math.max(0,copy.scrollHeight-65);
    copy.remove();
    event.target.value="";
  }
  const headings=Array.from(text.matchAll(/^#{1,5}\s+(.+)$/gm));
  return <section className={"storydesk"+(focus?" full":"")} data-unsaved={changes.length>0?"true":undefined}>
    {error && <div className="warning" role="alert">{error} <button className="link" onClick={()=>{
      if(changes.length && !window.confirm("重新读取将丢弃未保存修改。继续吗？"))return;
      update({});retry(n=>n+1);
    }}>重新读取</button></div>}
    {!doc && !error && <p className="hint">正在读取小说资料…</p>}
    {doc && <>
      <div className="doc-pills">{docs.map(d=><button className="link" key={d.id} aria-current={d.id===id?"true":undefined} disabled={busy} onClick={()=>{select(d.id);warn("")}}>{d.title}{changes.includes(d)?" •":""}</button>)}</div>
      <header>
        {headings.length>0 && <select aria-label="跳转到小节" onChange={jump} defaultValue=""><option disabled value="">跳转到小节</option>{headings.map(h=><option key={h.index} value={h.index}>{h[1].slice(0,42)}</option>)}</select>}
        <button className="link" onClick={()=>focusMode(v=>!v)}>{focus?"退出专注":"专注编辑"}</button>
        <button className="solid" disabled={busy || !text.trim() || text===doc.content} onClick={save}>{busy?"保存中":"保存"+doc.title}</button>
      </header>
      <textarea key={id} ref={area} aria-label={doc.title} readOnly={busy} spellCheck={false} placeholder={doc.description} value={text}
        onKeyDown={e=>{if((e.ctrlKey||e.metaKey)&&e.key==="s"){e.preventDefault();save()}}}
        onChange={e=>update({...drafts,[id]:e.target.value})}/>
      <footer className="hint">{text.length.toLocaleString()} 字符　{changes.length?"未保存 · "+changes.map(d=>d.title).join("、"):"修改后按 Ctrl + S 保存当前资料"}</footer>
    </>}
  </section>;
}
