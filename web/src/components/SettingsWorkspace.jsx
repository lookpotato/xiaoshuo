import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import CharacterStorylines from "./CharacterStorylines";
import CreativeModules from "./CreativeModules";

const clone = (value) => JSON.parse(JSON.stringify(value));

function Field({ label, hint, children }) {
  return <label className="setting-field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

function DocumentEditor({ documents, activeId, onSelect, onChange }) {
  const active = documents.find((item) => item.id === activeId) || documents[0];
  if (!active) return <div className="empty">当前没有可编辑的规则文件</div>;
  return <div className="document-workspace">
    <nav className="document-list" aria-label="配置文件">
      {documents.map((document) => <button type="button" className={document.id === active.id ? "active" : ""} key={document.id} onClick={() => onSelect(document.id)}><strong>{document.title}</strong><small>{document.id}</small><i>{document.exists ? "已启用" : "可新建"}</i></button>)}
    </nav>
    <section className="document-editor">
      <div className="document-title"><div><strong>{active.title}</strong><small>{active.description}</small></div><code>{active.id}</code></div>
      <textarea aria-label={`${active.title}内容`} spellCheck="false" value={active.content} onChange={(event) => onChange(active.id, event.target.value)} />
      <p>保存后，下一次章节任务会直接读取这个模块。单文件最大 20 万字。</p>
    </section>
  </div>;
}

function SystemGeneral({ value, books, onChange }) {
  const update = (key, next) => onChange({ ...value, [key]: next });
  return <div className="settings-form-grid">
    <Field label="默认小说"><select value={value.default_book_id || ""} onChange={(event) => update("default_book_id", event.target.value)}>{books.map((book) => <option key={book.id} value={book.id}>{book.title}</option>)}</select></Field>
    <Field label="时区"><input value={value.timezone || ""} onChange={(event) => update("timezone", event.target.value)} /></Field>
    <Field label="全局锁时长（分钟）"><input type="number" min="10" max="1440" value={value.global_lock_minutes} onChange={(event) => update("global_lock_minutes", Number(event.target.value))} /></Field>
    <Field label="每日最大尝试"><input type="number" min="1" max="20" value={value.max_daily_attempts} onChange={(event) => update("max_daily_attempts", Number(event.target.value))} /></Field>
    <Field label="失败重试间隔（分钟）"><input type="number" min="0" max="1440" value={value.retry_delay_minutes} onChange={(event) => update("retry_delay_minutes", Number(event.target.value))} /></Field>
    <Field label="默认失败策略"><input value={value.default_failure_policy || ""} onChange={(event) => update("default_failure_policy", event.target.value)} /></Field>
  </div>;
}

function BookGeneral({ value, savedValue, authors, modelOptions, reasoningEfforts, onChange }) {
  const update = (key, next) => onChange({ ...value, [key]: next });
  const exemptionChapter = Number(value.word_count_exemption_chapter || value.next_chapter_number || 1);
  const exemptChapters = value.word_count_exempt_chapters || [];
  const setChapterExempt = (checked) => {
    const next = new Set(exemptChapters);
    if (checked) next.add(exemptionChapter);
    else next.delete(exemptionChapter);
    update("word_count_exempt_chapters", [...next].sort((a, b) => a - b));
  };
  return <div className="settings-form-grid">
    <Field label="书名"><input value={value.title || ""} onChange={(event) => update("title", event.target.value)} /></Field>
    <Field label="作者（必选）" hint="作者决定创作取舍；未绑定作者的小说不能启动生成"><select required value={value.author || ""} onChange={(event) => update("author", event.target.value)}><option value="" disabled>请选择作者</option>{authors.map((author) => <option key={author.id} value={author.id}>{author.name} · {author.id}</option>)}</select></Field>
    <Field label="当前使用模型" hint={`当前生效：${savedValue.codex_model} · ${savedValue.codex_reasoning_effort}。保存后，下一次规划、写作和审稿任务使用所选模型。`}><select value={value.codex_model} onChange={(event) => update("codex_model", event.target.value)}>{modelOptions.map((model) => <option key={model.id} value={model.id}>{model.label} · {model.id}</option>)}</select></Field>
    <Field label="推理档位" hint="与当前小说的模型一起保存，下一次任务生效。"><select value={value.codex_reasoning_effort} onChange={(event) => update("codex_reasoning_effort", event.target.value)}>{reasoningEfforts.map((effort) => <option key={effort} value={effort}>{effort}</option>)}</select></Field>
    <Field label="运行模式"><select value={value.mode} onChange={(event) => update("mode", event.target.value)}><option value="write_only">仅本地创作</option><option value="write_then_upload">创作并可上传</option></select></Field>
    <Field label="每日章节数"><input type="number" min="1" max="20" value={value.daily_chapter_target} onChange={(event) => update("daily_chapter_target", Number(event.target.value))} /></Field>
    <Field label="任务优先级"><input type="number" min="0" max="10000" value={value.priority} onChange={(event) => update("priority", Number(event.target.value))} /></Field>
    <Field label="读者门禁起始章"><input type="number" min="1" value={value.reader_gate_from_chapter} onChange={(event) => update("reader_gate_from_chapter", Number(event.target.value))} /></Field>
    <Field label="默认发布时间"><input value={value.schedule_time || ""} onChange={(event) => update("schedule_time", event.target.value)} /></Field>
    <Field label="每日发布时间" hint="多个时间用逗号分隔"><input value={(value.default_publish_times || []).join(", ")} onChange={(event) => update("default_publish_times", event.target.value.split(/[,，]/).map((item) => item.trim()).filter(Boolean))} /></Field>
    <Field label="启用本书"><label className="switch-line"><input type="checkbox" checked={value.enabled} onChange={(event) => update("enabled", event.target.checked)} />参与批量任务</label></Field>
    <Field label="本书篇幅目标" hint="启用时按本书目标字数提示写作节奏；超出目标不会强制删减或扩大审稿范围。关闭后不提供字数目标，质量验收照常执行。"><label className="switch-line"><input type="checkbox" checked={value.word_count_limit_enabled !== false} onChange={(event) => update("word_count_limit_enabled", event.target.checked)} />启用本书篇幅目标</label></Field>
    <Field label="单章篇幅豁免" hint={`当前已豁免：${exemptChapters.length ? exemptChapters.map((chapter) => `第${chapter}章`).join("、") : "无"}`}>
      <div className="settings-form-grid">
        <input aria-label="设置豁免的章节号" type="number" min="1" step="1" value={exemptionChapter} onChange={(event) => update("word_count_exemption_chapter", Math.max(1, Number(event.target.value) || 1))} />
        <label className="switch-line"><input type="checkbox" checked={exemptChapters.includes(exemptionChapter)} onChange={(event) => setChapterExempt(event.target.checked)} />第 {exemptionChapter} 章不参考篇幅目标</label>
      </div>
    </Field>
    <Field label="备注"><textarea className="short-textarea" value={value.note || ""} onChange={(event) => update("note", event.target.value)} /></Field>
  </div>;
}


export default function SettingsWorkspace({ scope, books, bookId, onBookChange, onNotice, onSaved }) {
  const [settings, setSettings] = useState(null);
  const [draft, setDraft] = useState(null);
  const [activeDocument, setActiveDocument] = useState("");
  const [policyText, setPolicyText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestVersion = useRef(0);
  const query = scope === "system" ? "scope=system" : `scope=book&book_id=${encodeURIComponent(bookId)}`;

  async function load() {
    const version = ++requestVersion.current;
    setBusy(true); setError("");
    try {
      const next = await api(`/api/settings?${query}`);
      if (version !== requestVersion.current) return;
      setSettings(next); setDraft(clone(next));
      setPolicyText(next.writing_policy ? JSON.stringify(next.writing_policy, null, 2) : "");
      setActiveDocument((current) => next.documents.some((item) => item.id === current) ? current : next.documents[0]?.id || "");
    } catch (nextError) {
      if (version === requestVersion.current) setError(nextError.message);
    } finally {
      if (version === requestVersion.current) setBusy(false);
    }
  }

  useEffect(() => {
    load();
    return () => { requestVersion.current += 1; };
  }, [scope, bookId]);
  const dirty = useMemo(() => settings && draft && (JSON.stringify(settings) !== JSON.stringify(draft) || (scope === "system" && policyText !== JSON.stringify(settings.writing_policy, null, 2))), [settings, draft, policyText, scope]);

  function updateDocument(id, content) {
    setDraft((current) => ({ ...current, documents: current.documents.map((item) => item.id === id ? { ...item, content } : item) }));
  }

  async function save() {
    if (!draft || busy) return;
    setBusy(true); setError("");
    try {
      let writingPolicy;
      if (scope === "system") {
        try { writingPolicy = JSON.parse(policyText); }
        catch { throw new Error("底层模块 JSON 格式不正确"); }
      }
      const payload = {
        scope,
        book_id: scope === "book" ? bookId : undefined,
        config_revision: draft.config_revision,
        author_config_revision: draft.author_config_revision,
        general: draft.general,
        generation_version: scope === "system" ? draft.generation_version : undefined,
        generation_version_revision: scope === "system" ? draft.generation_version_revision : undefined,
        registry: draft.registry,
        writing_policy: writingPolicy,
        documents: draft.documents.filter((item) => item.exists || item.content.trim()).map(({ id, revision, content }) => ({ id, revision, content })),
      };
      const result = await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      setSettings(result.settings); setDraft(clone(result.settings));
      setPolicyText(result.settings.writing_policy ? JSON.stringify(result.settings.writing_policy, null, 2) : "");
      onNotice("设置已保存，将从下一次章节任务开始生效"); onSaved();
    } catch (nextError) { setError(nextError.message); onNotice(nextError.message); }
    finally { setBusy(false); }
  }

  async function deleteBook() {
    if (scope !== "book" || !draft || busy || draft.locked) return;
    const title = settings.registry.title;
    if (!window.confirm(`确定删除《${title}》吗？\n\n作品会从列表移除，全部文件将进入本地可恢复回收目录。`)) return;
    const confirmedTitle = window.prompt(`第二次确认：请输入完整书名\n${title}`);
    if (confirmedTitle === null) return;
    if (confirmedTitle !== title) { setError("书名不一致，已取消删除"); return; }
    if (!window.confirm(`最后确认：删除《${title}》？\n\n请先检查作品编号：${bookId}\n确认后立即执行。`)) return;
    setBusy(true); setError("");
    try {
      const result = await api("/api/book/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        book_id: bookId,
        config_revision: settings.config_revision,
        confirm_title: confirmedTitle,
        confirm_book_id: bookId,
      }) });
      onNotice(`已删除《${title}》；文件保存在 ${result.deletion.trash_path}`);
      await onSaved();
    } catch (nextError) { setError(nextError.message); onNotice(nextError.message); }
    finally { setBusy(false); }
  }

  const draftMatchesScope = draft?.scope === scope && (scope === "system" || draft.book_id === bookId);
  if (!draftMatchesScope) return <article className="panel settings-loading">{error || "正在读取模块化配置……"}</article>;
  return <section className="settings-page" data-unsaved={dirty?"true":undefined}>
    <article className="panel settings-hero">
      <div><p className="eyebrow">{scope === "system" ? "SYSTEM SETTINGS" : "BOOK SETTINGS"}</p><h2>{scope === "system" ? "番茄系统设置" : `${draft.registry.title} · 小说设置`}</h2><p>{scope === "system" ? "控制所有小说共享的底层能力。每项规则按模块装配，不绑定某一本书。" : "控制这本书独有的文风、人物组织方式、世界观和系统提示词，不影响其他小说。"}</p></div>
      <div className="settings-actions"><button className="button ghost" onClick={()=>{if(!dirty || window.confirm("重新读取会放弃未保存的修改。继续吗？"))load()}} disabled={busy}>重新读取</button><button className="button save-settings" onClick={save} disabled={busy || !dirty || draft.locked}>{busy ? "处理中" : "保存设置"}</button></div>
    </article>
    {draft.locked && <div className="settings-lock"><strong>设置已锁定</strong><span>{draft.locked.message} · {draft.locked.book_id || "当前任务"}</span></div>}
    {scope === "book" && draft.author_binding_error && <div className="settings-error"><strong>作者未绑定</strong><span>{draft.author_binding_error}。请选择作者并保存后才能启动生成。</span></div>}
    {error && <div className="settings-error">{error}</div>}

    <article className="panel settings-section">
      <div className="panel-head"><div><p className="eyebrow">BASICS</p><h2>{scope === "system" ? "运行底座" : "作品运行参数"}</h2></div></div>
      {scope === "system" ? <SystemGeneral value={draft.general} books={books} onChange={(general) => setDraft({ ...draft, general })} /> : <BookGeneral value={draft.registry} savedValue={settings.registry} authors={draft.authors} modelOptions={draft.model_options} reasoningEfforts={draft.reasoning_efforts} onChange={(registry) => setDraft({ ...draft, registry })} />}
    </article>
    {scope === "book" && <details className="fold"><summary>人物支线与进展</summary><CharacterStorylines bookId={bookId} onNotice={onNotice} /></details>}
    <details className="fold"><summary>{scope==="system"?"高级设置 · 生成版本、作者和底层模块":"高级创作模块与规则"}</summary>
    {scope === "system" && <article className="panel settings-section">
      <div className="panel-head"><div><p className="eyebrow">GENERATION VERSION</p><h2>生成版本</h2><p className="section-description">当前使用 {draft.generation_version.toUpperCase()}。保存后，下一次章节任务按所选版本运行。</p></div></div>
      <div className="module-grid">{draft.generation_versions.map((version) => <label className="module-card" key={version.id}>
        <input type="radio" name="generation-version" value={version.id} checked={draft.generation_version === version.id} onChange={() => setDraft({ ...draft, generation_version: version.id })} />
        <div><strong>{version.name}</strong><p>{version.description}</p></div>
      </label>)}</div>
    </article>}
    {scope === "book" && <CreativeModules draft={draft} onChange={updateDocument} />}

    {scope === "system" && <article className="panel settings-section">
      <div className="panel-head"><div><p className="eyebrow">AUTHOR REGISTRY</p><h2>作者模块</h2><p className="section-description">作者不是通用文风标签，而是作品取舍的负责人。每本小说必须绑定这里的一名作者。</p></div><span className="count-label">{draft.authors.length} 名作者</span></div>
      <div className="module-grid">{draft.authors.map((author) => <div className="module-card" key={author.id}><span className="module-dot enabled" /><div><strong>{author.name}</strong><small>{author.id} · {author.calibration_status} · {author.unknown_count} 项待校准</small>{author.introduction && <p>{author.introduction}</p>}{author.specialties?.length > 0 && <small>擅长：{author.specialties.join(" · ")}</small>}</div></div>)}</div>
    </article>}
    {scope === "system" && <article className="panel settings-section">
      <div className="panel-head"><div><p className="eyebrow">MODULE REGISTRY</p><h2>底层能力模块</h2></div><span className="count-label">{draft.modules.length} 个模块</span></div>
      <div className="module-grid">{draft.modules.map((module) => <div className="module-card" key={module.id}><span className={module.enabled ? "module-dot enabled" : "module-dot"} /><div><strong>{module.id}</strong><small>{module.rules.length ? module.rules.join(" · ") : `${module.field_count} 个内联规则`}</small></div></div>)}</div>
      <Field label="模块注册表（JSON）" hint="可增加新模块或调整规则；共享文档仍保持独立文件"><textarea className="policy-editor" spellCheck="false" value={policyText} onChange={(event) => setPolicyText(event.target.value)} /></Field>
    </article>}
    <article className="panel settings-section">
      <div className="panel-head"><div><p className="eyebrow">PROMPT MODULES</p><h2>{scope === "system" ? "共享底层提示模块" : "单书创作模块"}</h2></div><span className="count-label">{draft.documents.filter((item) => item.exists).length}/{draft.documents.length}</span></div>
      <DocumentEditor documents={draft.documents} activeId={activeDocument} onSelect={setActiveDocument} onChange={updateDocument} />
    </article>
    </details>
    {scope==="book" && <details className="fold"><summary>管理作品</summary>{scope === "book" && <button className="button ghost" style={{ color: "#b43e38" }} onClick={deleteBook} disabled={busy || draft.locked}>删除小说</button>}</details>}
  </section>;
}
