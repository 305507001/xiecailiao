"use strict";
/* ============ 通用工具 ============ */
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
const App = { config: null, pages: {} };

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, opts) {
  opts = opts || {};
  const init = { method: opts.method || (opts.body !== undefined ? "POST" : "GET"), headers: {} };
  if (opts.body !== undefined) {
    if (opts.raw) { init.body = opts.body; }
    else { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  }
  Object.assign(init.headers, opts.headers || {});
  let resp;
  try { resp = await fetch(path, init); }
  catch (e) { throw new Error("连不上程序，请确认黑色窗口没有被关闭"); }
  const ctype = resp.headers.get("Content-Type") || "";
  if (!ctype.includes("application/json")) {
    if (!resp.ok) throw new Error("请求失败（" + resp.status + "）");
    return resp;
  }
  const data = await resp.json();
  if (!resp.ok || data.error) {
    throw new Error((data.error || "请求失败") + (data.detail ? "\n详细信息：" + data.detail : ""));
  }
  return data;
}

/* 读取 NDJSON 流：onItem(obj)。返回 {promise, abort} */
function streamApi(path, body, onItem) {
  const ctrl = new AbortController();
  const promise = (async () => {
    let resp;
    try {
      resp = await fetch(path, { method: "POST", body: JSON.stringify(body),
        headers: { "Content-Type": "application/json" }, signal: ctrl.signal });
    } catch (e) {
      if (e.name === "AbortError") return { aborted: true };
      throw new Error("连不上程序，请确认黑色窗口没有被关闭");
    }
    if (!resp.ok) {
      let msg = "请求失败（" + resp.status + "）";
      try { const d = await resp.json(); msg = d.error || msg; } catch (e) {}
      throw new Error(msg);
    }
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
          if (!line) continue;
          const obj = JSON.parse(line);
          if (obj.error) throw new Error(obj.error + (obj.detail ? "\n详细信息：" + obj.detail : ""));
          onItem(obj);
        }
      }
    } catch (e) {
      if (e.name === "AbortError") return { aborted: true };
      throw e;
    }
    return { aborted: false };
  })();
  return { promise, abort: () => ctrl.abort() };
}

function setStatus(el, kind, text) {
  if (typeof el === "string") el = $(el);
  if (!el) return;
  if (!kind) { el.className = "status"; el.textContent = ""; return; }
  el.className = "status show " + kind;
  el.innerHTML = (kind === "info" ? '<span class="spinner"></span>' : "") + esc(text);
}

/* 保存文件：独立窗口里弹“存储为”对话框；浏览器里走下载。返回给用户看的提示。 */
async function saveBlob(blob, filename) {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.save_file) {
    const b64 = await new Promise((res, rej) => {
      const r = new FileReader();
      r.onload = () => res(String(r.result).split(",")[1]);
      r.onerror = () => rej(new Error("读取文件失败"));
      r.readAsDataURL(blob);
    });
    const path = await window.pywebview.api.save_file(filename, b64);
    return path ? "已保存到：" + path : "已取消保存。";
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  return "已保存，在浏览器的“下载”里。";
}

function toast(text) {
  const t = $("#toast"); t.textContent = text; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), 2500);
}

/* 复制文字到剪贴板，返回是否成功 */
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
    ta.remove();
    return ok;
  }
}
function openModal(html) { $("#modal-body").innerHTML = html; $("#modal").classList.add("show"); }
function closeModal() { $("#modal").classList.remove("show"); }
$("#modal").addEventListener("click", e => { if (e.target.id === "modal") closeModal(); });

function docTypeOptions(selected, extra) {
  const types = (App.config && App.config.doc_types) || [];
  let html = extra ? extra : "";
  for (const t of types) html += `<option value="${esc(t)}"${t === selected ? " selected" : ""}>${esc(t)}</option>`;
  return html;
}

/* ============ 拖放文件 ============ */
function hasFiles(e) { return e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files"); }
// 文件拖到页面其他地方时什么也不做（否则窗口会直接打开那个文件，把程序页面替换掉）
window.addEventListener("dragover", e => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("drop", e => { if (hasFiles(e)) e.preventDefault(); });
function enableFileDrop(el, onFiles, hint) {
  if (!el) return;
  let depth = 0;
  if (hint) el.dataset.dropHint = hint;
  el.addEventListener("dragenter", e => { if (!hasFiles(e)) return; e.preventDefault(); depth++; el.classList.add("drop-over"); });
  el.addEventListener("dragover", e => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; });
  el.addEventListener("dragleave", e => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) el.classList.remove("drop-over"); });
  el.addEventListener("drop", e => {
    if (!hasFiles(e)) return;
    e.preventDefault(); e.stopPropagation(); depth = 0; el.classList.remove("drop-over");
    onFiles(e.dataTransfer.files);
  });
}

/* ============ 页面切换 ============ */
function showPage(name) {
  if (name !== "write" && App.pages.write && App.pages.write.onHide) App.pages.write.onHide();
  $$("nav.tabs button").forEach(b => b.classList.toggle("active", b.dataset.page === name));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + name));
  const pg = App.pages[name];
  if (pg && pg.onShow) pg.onShow();
}
$$("nav.tabs button").forEach(b => b.addEventListener("click", () => showPage(b.dataset.page)));

/* ============ 设置页 ============ */
App.pages.settings = (() => {
  const fields = ["base_url", "api_key", "model_write", "model_fast", "disable_thinking", "temperature",
    "font_scheme", "line_spacing_pt", "recent_years", "heading3_bold", "doc_types", "ui_theme",
    "margin_top_cm", "margin_bottom_cm", "margin_left_cm", "margin_right_cm"];
  let presets = {};

  function applyTheme(t) { document.documentElement.dataset.theme = t || "kmt"; }
  $("#cfg-ui_theme").addEventListener("change", e => applyTheme(e.target.value));
  function fill(cfg) {
    applyTheme(cfg.ui_theme);
    for (const k of fields) {
      const el = $("#cfg-" + k);
      if (!el) continue;
      if (el.type === "checkbox") el.checked = !!cfg[k];
      else if (k === "doc_types") el.value = (cfg[k] || []).join("、");
      else el.value = cfg[k] == null ? "" : cfg[k];
    }
  }
  function read() {
    const out = {};
    for (const k of fields) {
      const el = $("#cfg-" + k);
      if (el.type === "checkbox") out[k] = el.checked;
      else if (k === "doc_types") out[k] = el.value.split(/[、,，;；\s]+/).filter(Boolean);
      else out[k] = el.value.trim();
    }
    return out;
  }
  function renderPresets() {
    $("#preset-buttons").innerHTML = Object.keys(presets).map(n =>
      `<button class="btn secondary small" data-preset="${esc(n)}">${esc(n)}</button>`).join("");
    $$("#preset-buttons button").forEach(b => b.addEventListener("click", () => {
      const p = presets[b.dataset.preset];
      for (const k in p) {
        const el = $("#cfg-" + k);
        if (!el) continue;
        if (el.type === "checkbox") el.checked = !!p[k]; else el.value = p[k];
      }
      toast("已填入“" + b.dataset.preset + "”，请填写密钥后测试连接并保存");
    }));
  }

  $("#toggle-key").addEventListener("click", () => {
    const el = $("#cfg-api_key");
    el.type = el.type === "password" ? "text" : "password";
    $("#toggle-key").textContent = el.type === "password" ? "显示" : "隐藏";
  });
  $("#btn-save-config").addEventListener("click", async () => {
    setStatus("#settings-status", "info", "正在保存……");
    try {
      const d = await api("/api/config", { body: read() });
      App.config = d.config; fill(d.config);
      $("#key-missing").style.display = d.has_key ? "none" : "block";
      setStatus("#settings-status", "ok", "设置已保存。");
    } catch (e) { setStatus("#settings-status", "err", e.message); }
  });
  $("#btn-test-conn").addEventListener("click", async () => {
    setStatus("#settings-status", "info", "正在测试连接，请稍候（最多约半分钟）……");
    try {
      const d = await api("/api/test_connection", { body: read() });
      const lines = d.results.map(r => `${r.ok ? "✔" : "✘"} ${r.label}（${r.model}）：${r.message}` +
        (r.detail ? "\n    详细信息：" + r.detail : ""));
      setStatus("#settings-status", d.ok ? "ok" : "err",
        (d.ok ? "测试通过，记得点“保存设置”。\n" : "测试没有通过：\n") + lines.join("\n"));
    } catch (e) { setStatus("#settings-status", "err", e.message); }
  });

  return {
    onShow() { App.usage && App.usage.load(); },
    async load() {
      const d = await api("/api/config");
      App.config = d.config; presets = d.presets;
      fill(d.config); renderPresets();
      $("#data-dir").textContent = d.data_dir;
      $("#btn-quit").style.display = d.run_mode === "browser" ? "" : "none";
      $("#key-missing").style.display = d.has_key ? "none" : "block";
      return d;
    },
  };
})();

/* ============ 写材料（对话式） ============ */
App.pages.write = (() => {
  const EXAMPLES = ["写一篇在全局集体廉政谈话暨警示教育大会上的讲话稿", "写一篇本单位2026年度工作总结",
    "写一篇主题教育学习心得体会，1500字左右", "写一篇关于优化营商环境工作情况的汇报", "写一份安全生产专项整治工作方案"];
  const DETAIL = ["doc_type", "title", "occasion", "speaker", "date", "word_count", "materials", "requirements"];
  const S = { form: null, refs: [], docIds: [], outline: "", parts: [], stage: "none", handle: null, busy: false,
              stopped: false, checkItems: [], attach: { hero: [], chat: [] }, chatOn: false };

  /* ---------- 小工具 ---------- */
  function showChat(on) {
    S.chatOn = on;
    $("#wr-hero").style.display = on ? "none" : "";
    $("#wr-chat").style.display = on ? "flex" : "none";
  }
  function scrollChat() { const c = $("#chat-msgs"); c.scrollTop = c.scrollHeight; }
  function addMsg(role, text) {
    const el = document.createElement("div");
    el.className = "msg " + role;
    if (role === "user") el.innerHTML = '<div class="bubble"></div>';
    else el.innerHTML = '<div class="bubble"><div class="msg-stage"></div><div class="msg-text"></div><div class="msg-extra"></div></div>';
    $("#chat-msgs").appendChild(el);
    const m = { el, bubble: el.querySelector(".bubble"), stageEl: el.querySelector(".msg-stage"),
                text: el.querySelector(".msg-text") || el.querySelector(".bubble"), extra: el.querySelector(".msg-extra") };
    if (text) m.text.textContent = text;
    scrollChat();
    return m;
  }
  function stage(m, text) { m.stageEl.innerHTML = text ? '<span class="spinner"></span>' + esc(text) : ""; scrollChat(); }
  function setBusy(b) {
    S.busy = b;
    $("#chat-send").disabled = b;
    $("#chat-stop").style.display = b ? "" : "none";
  }
  /* 流式请求：onItem 处理每一行；返回 {aborted} */
  async function stream(path, body, onItem) {
    S.handle = streamApi(path, body, onItem);
    try { return await S.handle.promise; } finally { S.handle = null; }
  }
  $("#chat-stop").addEventListener("click", () => { S.stopped = true; if (S.handle) S.handle.abort(); });

  /* ---------- 可拖动的分隔线（记住宽度） ---------- */
  (() => {
    const lay = $("#wr-chat"), sp = $("#splitter");
    const saved = parseFloat(localStorage.getItem("xcl-chat-w") || "");
    if (saved >= 20 && saved <= 75) lay.style.setProperty("--chat-w", saved + "%");
    sp.addEventListener("mousedown", e => {
      e.preventDefault();
      sp.classList.add("drag"); lay.classList.add("dragging");
      const rect = lay.getBoundingClientRect();
      const move = ev => {
        const pct = Math.min(75, Math.max(20, (ev.clientX - rect.left) / rect.width * 100));
        lay.style.setProperty("--chat-w", pct.toFixed(1) + "%");
      };
      const up = () => {
        document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
        sp.classList.remove("drag"); lay.classList.remove("dragging");
        localStorage.setItem("xcl-chat-w", parseFloat(lay.style.getPropertyValue("--chat-w")));
      };
      document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
    });
    sp.addEventListener("dblclick", () => { lay.style.setProperty("--chat-w", "42%"); localStorage.removeItem("xcl-chat-w"); });
  })();

  /* ---------- 添加素材 ---------- */
  let attachTarget = "hero";
  $$("[data-attach]").forEach(b => b.addEventListener("click", () => { attachTarget = b.dataset.attach; $("#attach-file").click(); }));
  async function addAttachFiles(t, files) {
    files = Array.from(files || []);
    if (!files.length) return;
    toast(`正在读取 ${files.length} 个文件……`);
    for (const f of files) {
      try {
        const d = await api("/api/extract_text", { body: f, raw: true, headers: { "X-Filename": encodeURIComponent(f.name) } });
        S.attach[t].push(d);
      } catch (e) { toast(e.message); }
    }
    renderAttach(t);
  }
  $("#attach-file").addEventListener("change", async () => {
    await addAttachFiles(attachTarget, $("#attach-file").files);
    $("#attach-file").value = "";
  });
  // 把文件拖到首页输入框或对话栏上，就加为素材
  enableFileDrop($("#wr-hero .composer"), files => addAttachFiles("hero", files), "松开即可添加为素材");
  enableFileDrop($(".chat-col"), files => addAttachFiles("chat", files), "松开即可添加为素材");
  function renderAttach(t) {
    $("#" + t + "-attach").innerHTML = S.attach[t].map((a, i) =>
      `<span class="attach-chip">📎 ${esc(a.file)}（${a.chars}字）<b data-rm="${t}:${i}" title="移除">✕</b></span>`).join("");
  }
  document.addEventListener("click", e => {
    const rm = e.target.dataset && e.target.dataset.rm;
    if (!rm) return;
    const [t, i] = rm.split(":");
    S.attach[t].splice(+i, 1); renderAttach(t);
  });
  function takeAttach(t) {
    const list = S.attach[t]; S.attach[t] = []; renderAttach(t);
    return list;
  }

  /* ---------- 写作要求标签 ---------- */
  function renderChips() {
    const f = S.form || {};
    const chips = [f.doc_type, f.title && "《" + f.title + "》", f.occasion, f.speaker, f.word_count && "约" + f.word_count + "字",
      f.materials ? "素材 " + f.materials.length + " 字" : "未加素材"].filter(Boolean);
    $("#chat-chips").innerHTML = chips.map(c => `<span class="chip" title="${esc(c)}">${esc(c)}</span>`).join("") + '<span class="chip edit">✎ 修改</span>';
  }
  $("#chat-chips").addEventListener("click", () => {
    if (!S.form) return;
    const f = S.form;
    openModal(`<h2>写作要求</h2>
      <div class="form-row"><label>材料类型</label><div class="field"><select id="ed-doc_type" style="width:auto">${docTypeOptions(f.doc_type)}</select></div></div>
      <div class="form-row"><label>标题</label><div class="field"><input type="text" id="ed-title" value="${esc(f.title || "")}"></div></div>
      <div class="form-row"><label>场合与对象</label><div class="field"><input type="text" id="ed-occasion" value="${esc(f.occasion || "")}"></div></div>
      <div class="form-row"><label>讲话人</label><div class="field inline"><input type="text" id="ed-speaker" value="${esc(f.speaker || "")}">
        <input type="text" id="ed-date" placeholder="日期" value="${esc(f.date || "")}" style="width:200px"></div></div>
      <div class="form-row"><label>目标字数</label><div class="field"><input type="number" id="ed-word_count" value="${esc(f.word_count || "")}" style="width:140px"> 字</div></div>
      <div class="form-row"><label>要点与素材</label><div class="field"><textarea id="ed-materials" rows="8">${esc(f.materials || "")}</textarea></div></div>
      <div class="form-row"><label>其他要求</label><div class="field"><textarea id="ed-requirements" rows="2">${esc(f.requirements || "")}</textarea></div></div>
      <button class="btn" id="ed-save">保存</button><button class="btn gray" onclick="closeModal()">取消</button>`);
    $("#ed-save").addEventListener("click", () => {
      DETAIL.forEach(k => { const el = $("#ed-" + k); if (el) S.form[k] = el.value.trim(); });
      S.form.titleLocked = !!S.form.title; S.refsLoaded = false; S.refs = [];
      closeModal(); renderChips(); updateSubtitle();
      const m = addMsg("ai", "已更新写作要求。");
      m.extra.innerHTML = '<button class="btn small" data-act="outline">按新要求重新生成提纲</button>';
    });
  });

  /* ---------- 开始 ---------- */
  function readDetail() {
    const out = {};
    DETAIL.forEach(k => { const v = ($("#w-" + k).value || "").trim(); if (v) out[k] = v; });
    return out;
  }
  async function start(text) {
    text = (text || "").trim();
    const detail = readDetail();
    if (!text && !detail.title) { setStatus("#hero-status", "err", "先说说要写什么，或在“详细填写”里填上标题。"); return; }
    if (!App.config.api_key) { setStatus("#hero-status", "err", "还没有填写密钥，请先到“设置”页填写。"); return; }
    if (S.busy) return;
    setStatus("#hero-status");
    const files = takeAttach("hero");
    resetState();
    showChat(true);
    const um = addMsg("user", text || "（按详细填写的要求写）");
    if (files.length) um.bubble.insertAdjacentHTML("beforeend", "<div>" + files.map(a => `<span class="attach-chip">📎 ${esc(a.file)}</span>`).join(" ") + "</div>");
    const m = addMsg("ai");
    setBusy(true); S.stopped = false;
    try {
      let form = { doc_type: "其他", title: detail.title || "", occasion: "", speaker: "", date: "", word_count: 3000, requirements: "" };
      if (text) {
        stage(m, "正在理解你的需求……");
        const d = await api("/api/chat/start", { body: { message: text } });
        form = d.form;
        if (d.note) m.extra.insertAdjacentHTML("beforeend", `<div class="tip">${esc(d.note)}</div>`);
      }
      Object.assign(form, detail);
      form.titleLocked = !!detail.title;
      form.materials = [detail.materials, ...files.map(a => a.text)].filter(Boolean).join("\n\n");
      S.form = form;
      renderChips();
      await makeOutline(m);
    } catch (e) { stage(m, ""); m.text.textContent = "出错了：" + e.message; }
    finally { setBusy(false); saveSoon(); }
  }
  $("#hero-send").addEventListener("click", () => start($("#hero-input").value));
  enterToSend($("#hero-input"), () => start($("#hero-input").value));

  function resetState() {
    Object.assign(S, { form: null, refs: [], docIds: [], refsLoaded: false, outline: "", parts: [], stage: "none", checkItems: [] });
    $("#chat-msgs").innerHTML = "";
    $("#doc-sections").innerHTML = "";
    $("#doc-body").style.display = "none"; $("#doc-empty").style.display = "";
    $("#check-list").innerHTML = ""; setStatus("#check-status"); setStatus("#doc-status");
    $("#wr-chat").classList.add("solo");
  }
  $("#chat-new").addEventListener("click", () => newWriting());

  /* ---------- 提纲 ---------- */
  const COPY_OUTLINE_BTN = '<button class="btn gray small" data-act="copyoutline">复制提纲</button>';
  async function makeOutline(m, instruction) {
    if (!S.refs.length && !S.refsLoaded) {
      stage(m, "正在范文库里找相似的稿子……");
      const d = await api("/api/search", { body: S.form });
      S.refs = d.results; S.docIds = S.refs.map(r => r.doc_id); S.refsLoaded = true;
    }
    stage(m, instruction ? "正在按你的意见修改提纲……" : "正在拟提纲，文字会陆续出现……");
    const intro = document.createElement("div");
    intro.textContent = instruction ? "提纲已按你的意见修改：\n" : `好的，我来写《${S.form.title}》。先拟一份提纲，你看看：\n`;
    const body = document.createElement("div");
    body.className = "outline-body";
    m.text.innerHTML = ""; m.text.append(intro, body);
    let final = "";
    const r = instruction
      ? await stream("/api/outline/revise", { form: S.form, outline: S.outline, instruction, doc_ids: S.docIds },
          o => { if (o.t) { body.textContent += o.t; scrollChat(); } if (o.done) final = o.text; })
      : await stream("/api/outline", { form: S.form, doc_ids: S.docIds },
          o => { if (o.t) { body.textContent += o.t; scrollChat(); } if (o.done) final = o.text; });
    stage(m, "");
    if (r.aborted) { m.extra.insertAdjacentHTML("beforeend", '<div class="tip">已停止。可以再说一遍要求，重新生成。</div>'); return; }
    body.textContent = final;
    S.outline = final;
    const p = await api("/api/parse_outline", { body: { outline: final, form: S.form } });
    S.parts = p.parts;
    if (p.title && !S.form.titleLocked) S.form.title = p.title;
    renderChips();
    let extra = refsHtml();
    if (!S.form.materials) extra += '<div class="tip">💡 还没有本单位的具体数据或案例。可以直接在下面输入框里补充，或点“＋添加素材”上传文件；不补充也能写，缺的地方会用【待补充】占位。</div>';
    if (S.parts.length <= 2) extra += '<div class="tip">提纲里没有找到“一、”“二、”这样的一级标题，请说一下要怎么改，或点“重新生成提纲”。</div>';
    extra += S.stage === "written"
      ? '<button class="btn small" data-act="write">按新提纲重写全文</button>'
      : '<button class="btn small" data-act="write">按这个提纲写全文</button>';
    extra += COPY_OUTLINE_BTN + '<button class="btn gray small" data-act="outline">重新生成提纲</button>';
    m.extra.insertAdjacentHTML("beforeend", extra);
    if (S.stage === "none") S.stage = "outline";
    scrollChat();
  }
  function refsHtml() {
    const add = '<button class="btn gray small" data-act="addref">＋ 从范文库添加</button>';
    if (!S.refs.length) return '<div class="tip">范文库里没有找到相似的稿子。可以' + add + '手动挑几篇参考，或到“范文库”导入本单位的历史材料。</div>';
    return `<details><summary>参考了本单位 ${S.docIds.length} 篇范文（点开可去掉，也可以再添加）</summary>` +
      S.refs.map(r => `<label><input type="checkbox" data-ref="${r.doc_id}" ${S.docIds.includes(r.doc_id) ? "checked" : ""}>
        ${esc(r.title)}（${r.year || "年份未知"}）${r.same_type ? "" : ' <span class="tag other">非同类</span>'}</label>`).join("") +
      `<div>${add}</div><div class="hint">改动后，下次生成提纲或写作时生效；提纲的结构主要参考前 3 篇。</div></details>`;
  }
  // 勾选/取消某篇范文：只改这一篇，并同步对话里所有同一篇的勾选框
  $("#chat-msgs").addEventListener("change", e => {
    const id = e.target.dataset && e.target.dataset.ref;
    if (!id) return;
    const n = +id;
    if (e.target.checked) { if (!S.docIds.includes(n)) S.docIds.push(n); }
    else S.docIds = S.docIds.filter(x => x !== n);
    $$(`#chat-msgs input[data-ref="${n}"]`).forEach(x => { x.checked = e.target.checked; });
    saveSoon();
  });
  async function addRefs() {
    openModal(`<h2>从范文库添加参考范文</h2>
      <div class="inline" style="margin-bottom:8px"><input type="text" id="ar-q" placeholder="搜索标题或内容">
        <button class="btn small" id="ar-search">搜索</button></div>
      <div id="ar-list" style="max-height:50vh;overflow:auto"></div>
      <div style="margin-top:10px"><button class="btn" id="ar-ok">添加勾选的范文</button><button class="btn gray" onclick="closeModal()">取消</button></div>`);
    const load = async () => {
      const d = await api("/api/docs?q=" + encodeURIComponent($("#ar-q").value.trim()));
      $("#ar-list").innerHTML = d.docs.map(x => `<label class="result-item"><input type="checkbox" data-add="${x.id}" ${S.docIds.includes(x.id) ? "checked disabled" : ""}>
        <div><b>${esc(x.title)}</b> ${x.is_good ? '<span class="tag good">好稿</span>' : ""}${x.is_final ? '<span class="tag final">定稿</span>' : ""}
        <div class="meta">${esc(x.doc_type)} · ${x.year || "年份未知"}${S.docIds.includes(x.id) ? " · 已在参考中" : ""}</div></div></label>`).join("")
        || '<div class="hint">没有找到。可以换个关键词，或先到“范文库”导入。</div>';
      S._arDocs = d.docs;
    };
    $("#ar-search").addEventListener("click", load);
    $("#ar-q").addEventListener("keydown", ev => { if (ev.key === "Enter" && !ev.isComposing) load(); });
    await load();
    $("#ar-ok").addEventListener("click", () => {
      const picked = $$("#ar-list input[data-add]").filter(x => x.checked && !x.disabled).map(x => +x.dataset.add);
      closeModal();
      if (!picked.length) return;
      const added = [];
      for (const id of picked.reverse()) {
        const d = (S._arDocs || []).find(x => x.id === id);
        if (!d) continue;
        S.refs = [{ doc_id: d.id, title: d.title, year: d.year, doc_type: d.doc_type, summary: d.summary,
                    same_type: !S.form || d.doc_type === S.form.doc_type }].concat(S.refs.filter(r => r.doc_id !== d.id));
        S.docIds = [d.id].concat(S.docIds.filter(x => x !== d.id));     // 手动添加的排在最前面，优先参考
        added.push(d.title);
      }
      S.refsLoaded = true;
      const m = addMsg("ai", `已添加 ${added.length} 篇参考范文：${added.map(t => "《" + t + "》").join("、")}。下次生成提纲或写作时会优先参考它们。`);
      m.extra.innerHTML = refsHtml() + '<button class="btn small" data-act="outline">按新的参考范文重新生成提纲</button>';
      saveSoon();
    });
  }
  $("#chat-msgs").addEventListener("click", async e => {
    const act = e.target.dataset && e.target.dataset.act;
    if (!act) return;
    if (act === "copyoutline") {
      const body = e.target.closest(".msg").querySelector(".outline-body");
      toast(body && await copyText(body.innerText.trim()) ? "已复制提纲" : "复制没有成功，请选中提纲后按 Ctrl+C");
      return;
    }
    if (S.busy) { toast("请先等当前步骤完成，或点“停止”"); return; }
    if (act === "addref") { addRefs(); return; }
    if (act === "outline") { await guarded(async m => makeOutline(m)); }
    if (act === "write") {
      if (S.stage === "written" && !confirm("按提纲重写全文？右侧现有全文（包括你的手动修改）会被替换。")) return;
      await guarded(async m => writeAll(m, e.target.dataset.instr || ""));
    }
  });
  async function guarded(fn) {
    const m = addMsg("ai");
    setBusy(true); S.stopped = false;
    try { await fn(m); }
    catch (e) { stage(m, ""); m.text.textContent = (m.text.textContent ? m.text.textContent + "\n" : "") + "出错了：" + e.message; }
    finally { setBusy(false); saveSoon(); }
  }

  /* ---------- 写全文 ---------- */
  function updateSubtitle() {
    const sp = S.form && S.form.doc_type === "讲话稿";
    $("#doc-subtitle").style.display = sp ? "" : "none";
    if (sp && !$("#doc-subtitle").value && S.form.occasion)
      $("#doc-subtitle").value = "——在" + S.form.occasion.split(/[，,]/)[0] + "上的讲话";
  }
  function buildDoc() {
    $("#wr-chat").classList.remove("solo");
    $("#doc-empty").style.display = "none"; $("#doc-body").style.display = "";
    $("#doc-title").value = S.form.title || "";
    updateSubtitle();
    $("#doc-sections").innerHTML = S.parts.map((p, i) => `<div class="dsec" id="dsec-${i}">
      <div class="dsec-bar"><span>${esc(p.name)}</span><span class="dsec-st" id="dsec-st-${i}">等待中</span><span class="flex"></span>
        <button class="btn gray" data-rw="${i}">重写这段</button></div>
      <div class="dsec-text" id="dsec-text-${i}" contenteditable="true" spellcheck="false"></div></div>`).join("");
    setStatus("#check-status"); $("#check-list").innerHTML = "";
  }
  function blockText(i) { const b = $("#dsec-text-" + i); return b ? b.innerText.replace(/\n{2,}/g, "\n").trim() : ""; }
  function allTexts() { return S.parts.map((_, i) => blockText(i)); }
  function docText() { return allTexts().filter(Boolean).join("\n"); }

  async function writeSection(i, instruction) {
    const box = $("#dsec-text-" + i), st = $("#dsec-st-" + i), sec = $("#dsec-" + i);
    const current = blockText(i);
    sec.classList.add("busy"); st.textContent = instruction ? "正在按意见重写……" : "正在写……";
    sec.scrollIntoView({ behavior: "smooth", block: "nearest" });
    box.textContent = "";
    let final = null;
    try {
      const r = await stream("/api/section", { form: S.form, outline: S.outline, part_index: i, written: allTexts(),
        doc_ids: S.docIds, instruction: instruction || "", current_text: current },
        o => { if (o.t) box.textContent += o.t; if (o.done) final = o.text; });
      if (r.aborted) { st.textContent = "已停止"; if (!box.textContent.trim()) box.textContent = current; return false; }
      box.innerHTML = fmtBlock(final);
      st.textContent = "✔ " + final.length + " 字";
      return true;
    } catch (e) {
      st.textContent = "出错"; if (!box.textContent.trim()) box.textContent = current;
      throw e;
    } finally { sec.classList.remove("busy"); }
  }
  async function writeAll(m, instruction) {
    if (!S.parts.length) throw new Error("还没有提纲");
    const keep = S.stage === "written";
    if (!keep || !instruction) buildDoc();
    stage(m, instruction ? "正在按意见重写全文……" : "开始写全文，右侧会一段一段出现……");
    const n = S.parts.length;
    for (let i = 0; i < n; i++) {
      stage(m, `正在写第 ${i + 1}/${n} 部分：${S.parts[i].name}`);
      const ok = await writeSection(i, instruction);
      if (!ok || S.stopped) {
        stage(m, "");
        m.text.textContent = `已停止（写到第 ${i + 1} 部分）。可以说“继续写”或点下面的按钮。`;
        m.extra.innerHTML = '<button class="btn small" data-act="write">从头重写全文</button>';
        S.stage = "written";
        return;
      }
    }
    S.stage = "written";
    stage(m, "");
    m.text.textContent = instruction ? "已按你的意见重写全文。" : "全文写好了，在右侧可以直接修改。正在自动核对……";
    m.extra.innerHTML = '<div class="tip">想改哪里直接说，比如“第二部分多写点案例”“开头再简短些”“整体压到2500字”。也可以在右侧<b>选中一句话写批注</b>，只改那一处；或在某一段上点“重写这段”。</div>';
    await runCheck(!instruction);
    m.text.textContent = instruction ? "已按你的意见重写全文，并重新核对。" : "全文写好了，已自动核对，结果在右侧下方。";
  }
  $("#doc-sections").addEventListener("click", e => {
    const i = e.target.dataset && e.target.dataset.rw;
    if (i === undefined) return;
    const inp = $("#chat-input");
    inp.value = `重写“${S.parts[+i].name}”：`;
    inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length);
    toast("在左下方写上要怎么改，然后发送；不写也行，直接发送就是重写");
  });

  /* ---------- 对话 ---------- */
  async function send() {
    const inp = $("#chat-input");
    const text = inp.value.trim();
    const files = S.attach.chat;
    if (!text && !files.length) return;
    if (S.busy) { toast("请先等当前步骤完成，或点“停止”"); return; }
    if (!S.form) return;
    takeAttach("chat"); inp.value = "";
    const um = addMsg("user", text);
    if (files.length) {
      um.bubble.insertAdjacentHTML("beforeend", "<div>" + files.map(a => `<span class="attach-chip">📎 ${esc(a.file)}</span>`).join(" ") + "</div>");
      S.form.materials = [S.form.materials, ...files.map(a => a.text)].filter(Boolean).join("\n\n");
      renderChips();
    }
    await guarded(async m => {
      if (!text) { afterMaterial(m, files.map(a => "《" + a.file + "》").join("、")); return; }
      if (/^继续写/.test(text) && S.stage === "written") {
        const from = S.parts.findIndex((_, i) => !blockText(i));
        if (from >= 0) {
          for (let i = from; i < S.parts.length; i++) {
            stage(m, `正在写第 ${i + 1}/${S.parts.length} 部分：${S.parts[i].name}`);
            if (!(await writeSection(i)) || S.stopped) { stage(m, ""); m.text.textContent = "已停止。"; return; }
          }
          stage(m, ""); m.text.textContent = "剩下的部分写好了，正在核对……"; await runCheck(false); m.text.textContent = "剩下的部分写好了，已重新核对。";
          return;
        }
      }
      stage(m, "正在理解你的意思……");
      const r = await api("/api/chat/route", { body: { message: text, stage: S.stage, parts: S.parts.map(p => p.name) } });
      if (r.action === "revise_outline") return makeOutline(m, r.instruction || text);
      if (r.action === "add_material") {
        S.form.materials = [S.form.materials, text].filter(Boolean).join("\n\n"); renderChips();
        stage(m, ""); return afterMaterial(m, "这些内容");
      }
      if (r.action === "rewrite_part") {
        const i = r.part_index;
        stage(m, `正在按意见重写“${S.parts[i].name}”……`);
        const ok = await writeSection(i, r.instruction || text);
        stage(m, "");
        m.text.textContent = ok ? `已重写“${S.parts[i].name}”。` : "已停止。";
        if (ok) await runCheck(false);
        return;
      }
      if (r.action === "rewrite_all") return writeAll(m, r.instruction || text);
      // chat
      stage(m, "");
      let final = "";
      const res = await stream("/api/chat/reply", { form: S.form, outline: S.outline, message: text },
        o => { if (o.t) { m.text.textContent += o.t; scrollChat(); } if (o.done) final = o.text; });
      if (!res.aborted && final) m.text.textContent = final;
    });
  }
  function afterMaterial(m, what) {
    if (S.stage === "written") {
      m.text.textContent = `已把${what}加入素材。要用新素材重写哪部分？直接说，比如“用新素材重写第一部分”；也可以点下面的按钮。`;
      m.extra.innerHTML = '<button class="btn small" data-act="write" data-instr="请充分使用新补充的素材">用新素材重写全文</button>';
    } else {
      m.text.textContent = `已把${what}加入素材，写全文时会用上。`;
      m.extra.innerHTML = '<button class="btn small" data-act="outline">结合新素材重新生成提纲</button>' +
        (S.outline ? '<button class="btn gray small" data-act="write">直接按现有提纲写全文</button>' : "");
    }
  }
  $("#chat-send").addEventListener("click", send);
  enterToSend($("#chat-input"), send);
  function enterToSend(el, fn) {
    el.addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); fn(); }
    });
  }


  /* ---------- 公文格式显示：每行一段，按层级标题用对应字体（与导出 Word 一致） ---------- */
  const H_RX = [[1, /^[一二三四五六七八九十]+、/], [2, /^[（(][一二三四五六七八九十]+[）)]/], [3, /^\d+[\.．、](?!\d)/], [4, /^[（(]\d+[）)]/]];
  function headLevel(line) { for (const [l, rx] of H_RX) if (rx.test(line)) return l; return 0; }
  function headEnd(line) {             // “（一）加强组织领导。正文……”只把标题部分设成标题字体
    const m = /[。！？；：:]/.exec(line);
    return m && m.index + 1 < line.length && m.index + 1 <= 60 ? m.index + 1 : line.length;
  }
  /* ranges: [{s, e, idx, c, title}]（在整段文字里的位置）→ HTML */
  function fmtBlock(text, ranges) {
    ranges = ranges || [];
    const lines = String(text || "").split("\n");
    let pos = 0, html = "";
    lines.forEach((line, li) => {
      const lvl = headLevel(line), hEnd = lvl ? headEnd(line) : 0;
      const cls = "gw-p" + (lvl ? " gw-l" + lvl : "") + (pos === 0 && /^.{1,12}[：:]$/.test(line) ? " gw-salute" : "");
      const cuts = new Set([0, line.length]);
      if (lvl) cuts.add(hEnd);
      const points = [];     // “一是……”：到第一个标点为止加粗
      const prx = /(^|[。；;！？：:，,\s])([一二三四五六七八九十]+是[^。；;！？，,]{1,40}?[。；;！？：:，,])/g;
      let pm;
      while ((pm = prx.exec(line))) { const a0 = pm.index + pm[1].length; points.push([a0, a0 + pm[2].length]); cuts.add(a0); cuts.add(a0 + pm[2].length); prx.lastIndex = a0 + pm[2].length; }
      ranges.forEach(r => { [r.s - pos, r.e - pos].forEach(x => { if (x > 0 && x < line.length) cuts.add(x); }); });
      const pts = Array.from(cuts).sort((a, b) => a - b);
      let inner = "";
      const opened = new Set();
      for (let k = 0; k < pts.length - 1; k++) {
        const a = pts[k], b = pts[k + 1], seg = esc(line.slice(a, b));
        const r = ranges.find(x => x.s <= pos + a && x.e >= pos + b);
        let piece = r ? `<mark class="${r.c}"${opened.has(r.idx) ? "" : ` id="mk-${r.idx}"`} title="${esc(r.title || "")}">${seg}</mark>` : seg;
        if (r) opened.add(r.idx);
        if (lvl && a < hEnd) piece = `<span class="gw-h${lvl}">${piece}</span>`;
        else if (points.some(([x, y]) => a >= x && b <= y)) piece = `<span class="gw-pt">${piece}</span>`;
        inner += piece;
      }
      html += `<div class="${cls}">${inner || "<br>"}</div>`;
      pos += line.length + 1;
    });
    return html;
  }
  /* 在“按行拼接的文字”里，算出某个位置的偏移（选中批注用） */
  function textOffset(block, node, off) {
    const lines = Array.from(block.querySelectorAll(":scope > .gw-p"));
    if (!lines.length) { const r = document.createRange(); r.selectNodeContents(block); r.setEnd(node, off); return r.toString().length; }
    let base = 0;
    for (const ln of lines) {
      if (ln.contains(node) || ln === node) { const r = document.createRange(); r.selectNodeContents(ln); r.setEnd(node, off); return base + r.toString().length; }
      base += ln.textContent.length + 1;
    }
    return base;
  }

  /* ---------- 批注修改：选中文字 → 写意见 → 只改这一处 ---------- */
  const QUICK = ["更精炼", "更具体", "换个说法", "语气更严肃", "更有感染力", "补充数据占位"];
  $("#sel-quick").innerHTML = QUICK.map(q => `<button data-q="${q}">${q}</button>`).join("");
  let SEL = null;
  function clearSelHL() { if (window.CSS && CSS.highlights) CSS.highlights.delete("xcl-sel"); }
  function hidePop() {
    if (SEL && SEL.handle) SEL.handle.abort();
    SEL = null; $("#sel-pop").style.display = "none"; clearSelHL();
  }
  /* 选中后先出小工具条，点“写批注”才弹批注框。批注框会把光标放进输入框、页面选中随之消失，
     所以不能一选中就弹，否则没法复制。 */
  let BAR = null;                     // {text, range, sel}；sel 为空表示这次选中只能复制
  function hideBar() { BAR = null; $("#sel-bar").style.display = "none"; }
  function showBar(ev, text, range, sel) {
    hidePop();
    BAR = { text, range: range.cloneRange(), sel };
    const bar = $("#sel-bar");
    $("#sel-bar-note").style.display = sel ? "" : "none";
    bar.style.display = "";
    const w = bar.offsetWidth, h = bar.offsetHeight;
    bar.style.left = Math.min(Math.max(10, ev.clientX - w / 2), window.innerWidth - w - 10) + "px";
    bar.style.top = Math.min(Math.max(10, ev.clientY + 14), window.innerHeight - h - 10) + "px";
  }
  $("#sel-bar").addEventListener("mousedown", e => e.preventDefault());      // 点工具条时不丢掉选中
  $("#sel-bar-copy").addEventListener("click", async () => {
    if (!BAR) return;
    const text = BAR.text;
    hideBar();
    toast(await copyText(text) ? "已复制" : "复制没有成功，请选中文字后按 Ctrl+C");
  });
  $("#sel-bar-note").addEventListener("click", () => {
    if (!BAR || !BAR.sel) return;
    if (S.busy) { toast("请先等当前步骤完成"); return; }
    const { sel, range } = BAR;
    hideBar();
    SEL = sel;
    showSelPop(range, sel.text);
  });
  document.addEventListener("mousedown", e => { if (BAR && !e.target.closest("#sel-bar")) hideBar(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") hideBar(); });
  document.addEventListener("scroll", hideBar, true);
  document.addEventListener("selectionchange", () => { const x = window.getSelection(); if (BAR && (!x || x.isCollapsed)) hideBar(); });

  function currentRange() {
    const x = window.getSelection();
    return x && !x.isCollapsed && x.rangeCount && x.toString().trim().length > 1 ? x.getRangeAt(0) : null;
  }
  // 只有从提纲或正文里开始拖选才出工具条（点旁边的按钮时，页面上可能还留着之前的选中）
  let selFrom = null;
  document.addEventListener("mousedown", e => { selFrom = e.target.closest ? e.target.closest(".outline-body, .dsec-text") : null; });
  document.addEventListener("mouseup", ev => {
    const from = selFrom; selFrom = null;
    if (!from) return;
    setTimeout(() => {
      const range = currentRange();
      if (!range) return;
      const node = range.commonAncestorContainer, el = node.nodeType === 1 ? node : node.parentElement;
      if (from.classList.contains("outline-body")) {
        // 提纲：可以复制，也可以写批注 → 按批注改提纲，给出新的一版
        const text = window.getSelection().toString().trim();
        showBar(ev, text, range, from.contains(el) ? { mode: "outline", text, instruction: "" } : null);
        return;
      }
      // 右侧全文：同一部分里的文字可以批注；跨部分选中只能复制
      const block = el.closest(".dsec-text");
      if (!block) { showBar(ev, window.getSelection().toString(), range, null); return; }
      const i = +block.id.replace("dsec-text-", "");
      const s = textOffset(block, range.startContainer, range.startOffset);
      const text = blockText(i).slice(s, textOffset(block, range.endContainer, range.endOffset));
      showBar(ev, text, range, text.trim().length < 2 ? null : { i, s, e: s + text.length, text, orig: blockText(i), instruction: "" });
    }, 0);
  });
  function showSelPop(range, text) {
    if (window.CSS && CSS.highlights && window.Highlight) CSS.highlights.set("xcl-sel", new Highlight(range.cloneRange()));
    const pop = $("#sel-pop");
    $("#sel-quote").textContent = text.length > 90 ? text.slice(0, 90) + "……" : text;
    $("#sel-input").value = ""; $("#sel-result").style.display = "none"; setStatus("#sel-status");
    $("#sel-input").placeholder = SEL && SEL.mode === "outline" ? "写批注：提纲这里想怎么改？（回车提交）" : "写批注：这里想怎么改？（回车提交）";
    pop.style.display = "";
    const r = range.getBoundingClientRect(), h = pop.offsetHeight, w = pop.offsetWidth;
    let top = r.bottom + 8;
    if (top + h > window.innerHeight - 10) top = Math.max(10, r.top - h - 8);
    pop.style.top = top + "px";
    pop.style.left = Math.min(Math.max(10, r.left), window.innerWidth - w - 10) + "px";
    $("#sel-input").focus();
  }
  async function reviseSel(instruction) {
    if (!SEL) return;
    if (SEL.mode === "outline") {
      const text = SEL.text, ins = instruction || "这里改得更具体、更有条理";
      hidePop();
      const short = text.length > 40 ? text.slice(0, 40) + "……" : text;
      addMsg("user", `批注提纲「${short}」：${ins}`);
      await guarded(m => makeOutline(m, `只修改提纲中的这一处：“${text}”。修改意见：${ins}。提纲其他部分保持不变。`));
      return;
    }
    SEL.instruction = instruction;
    $("#sel-result").style.display = ""; $("#sel-new").textContent = "";
    setStatus("#sel-status", "info", "正在修改……");
    let final = "";
    SEL.handle = streamApi("/api/revise_selection", { form: S.form, part_text: SEL.orig, selected: SEL.text, instruction },
      o => { if (o.t) $("#sel-new").textContent += o.t; if (o.done) final = o.text; });
    try {
      const r = await SEL.handle.promise;
      if (!SEL) return;
      SEL.handle = null;
      if (r.aborted) return;
      $("#sel-new").textContent = final; SEL.result = final;
      setStatus("#sel-status");
    } catch (e) { if (SEL) { SEL.handle = null; setStatus("#sel-status", "err", e.message); } }
  }
  $("#sel-go").addEventListener("click", () => reviseSel($("#sel-input").value.trim()));
  $("#sel-input").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); reviseSel($("#sel-input").value.trim()); }
    if (e.key === "Escape") hidePop();
  });
  $("#sel-quick").addEventListener("click", e => { if (e.target.dataset.q) { $("#sel-input").value = e.target.dataset.q; reviseSel(e.target.dataset.q); } });
  $("#sel-again").addEventListener("click", () => { $("#sel-result").style.display = "none"; $("#sel-input").select(); $("#sel-input").focus(); });
  $("#sel-cancel2").addEventListener("click", hidePop);
  $("#sel-close").addEventListener("click", hidePop);
  document.addEventListener("mousedown", e => {
    if (SEL && !e.target.closest("#sel-pop") && !e.target.closest(".dsec-text")) hidePop();
  });
  $("#sel-accept").addEventListener("click", () => {
    if (!SEL || SEL.result == null) return;
    const block = $("#dsec-text-" + SEL.i), cur = blockText(SEL.i);
    let s = SEL.s;
    if (cur.slice(SEL.s, SEL.e) !== SEL.text) {
      s = cur.indexOf(SEL.text);
      if (s < 0) { setStatus("#sel-status", "err", "这段原文已经变动，请重新选中要改的文字。"); return; }
    }
    block.innerHTML = fmtBlock(cur.slice(0, s) + SEL.result + cur.slice(s + SEL.text.length));
    const short = SEL.text.length > 40 ? SEL.text.slice(0, 40) + "……" : SEL.text;
    addMsg("user", `批注「${short}」：${SEL.instruction || "润色"}`);
    addMsg("ai", `已按批注修改“${S.parts[SEL.i].name}”里的这一处。`);
    hidePop();
    runCheck(false);
    saveSoon();
    toast("已采用修改");
  });

  /* ---------- 核对、导出、复制、定稿 ---------- */
  function renderMarks(items) {
    const cls = { red: "outdated", yellow: "number", orange: "placeholder", blue: "verify", green: "verified" };
    let offset = 0;
    const used = [];
    S.parts.forEach((_, bi) => {
      const t = blockText(bi);
      if (!t) return;
      const start = offset, end = offset + t.length;
      const ranges = [];
      items.forEach((it, idx) => {
        if (it.start == null || it.start < start || it.end > end) return;
        if (used.some(r => it.start < r.end && it.end > r.start)) return;
        used.push(it); ranges.push({ s: it.start - start, e: it.end - start, idx, c: cls[it.level], title: it.message });
      });
      $("#dsec-text-" + bi).innerHTML = fmtBlock(t, ranges);
      offset = end + 1;
    });
  }
  /* 核对。full=true：本地检查 + 请模型列出需人工核实的表述（花 token）；
     full=false：只做本地检查（过时提法、数字、待补充，不花 token），上次模型列出的条目按文字重新定位后沿用。 */
  async function runCheck(full) {
    full = full !== false;
    const text = docText();
    if (!text) return;
    setStatus("#check-status", "info", full ? "正在核对（比对提法库、标出数字日期，并请模型列出需人工核实的表述）……" : "正在本地核对……");
    $("#check-list").innerHTML = "";
    try {
      const d = await api("/api/check", { body: { text, use_llm: full } });
      let items = d.items;
      if (!full) {
        const old = (S.checkItems || []).filter(x => x.type === "verify" || x.type === "verified");
        const kept = old.map(x => { const i = text.indexOf(x.text); return Object.assign({}, x, { start: i >= 0 ? i : null, end: i >= 0 ? i + x.text.length : null }); })
          .filter(x => x.start != null);
        const order = { red: 0, orange: 1, blue: 2, yellow: 3, green: 4 };
        items = items.concat(kept).sort((a, b) => order[a.level] - order[b.level] || (a.start ?? 1e9) - (b.start ?? 1e9));
      }
      S.checkItems = items;
      renderMarks(items);
      saveSoon();
      const c = t => items.filter(x => x.type === t).length;
      setStatus("#check-status", d.note ? "err" : "ok", (d.note ? d.note + "\n" : "") +
        `过时提法 ${c("outdated")} 处，待补充/待核实引用 ${c("placeholder")} 处，需人工核实 ${c("verify")} 处，数字日期 ${c("number")} 处` +
        (c("verified") ? `，已核实 ${c("verified")} 处。` : "。") +
        (full ? "" : "\n（改动后只做了本地核对；“需人工核实”沿用上次结果，想重新请模型核对点“重新核对”。）"));
      $("#check-list").innerHTML = items.map((it, i) => `<div class="check-item ${it.level}" data-i="${i}">
        <b>${esc(it.text)}</b><div class="hint">${esc(it.message)}${it.start == null ? "（原文中未找到）" : ""}</div>
        ${it.type === "verify" && it.scope === "public" ? `<div class="search-btns">
          <button class="btn gray small" data-search="baidu" title="在浏览器里用百度整句搜索">百度搜</button>
          <button class="btn gray small" data-search="bing" title="在浏览器里用必应搜索，只看人民网、新华网、求是网、共产党员网、中国政府网">必应搜（权威网站）</button>
        </div>` : ""}${it.type === "verify" ? `<div class="search-btns"><button class="btn gray small" data-ok="1" title="核实无误后点这里，以后再出现就不用再查">✔ 已核实，加入提法库</button></div>` : ""}</div>`).join("")
        || '<div class="hint">没有发现问题。仍请人工通读审定。</div>';
    } catch (e) { setStatus("#check-status", "err", e.message); }
  }
  $("#check-list").addEventListener("click", async e => {
    const el = e.target.closest(".check-item");
    if (!el) return;
    if (e.target.dataset && e.target.dataset.ok) { markVerified(S.checkItems[+el.dataset.i]); return; }
    const engine = e.target.dataset && e.target.dataset.search;
    if (engine) {
      const it = S.checkItems[+el.dataset.i];
      try { await api("/api/open_search", { body: { text: it.text, engine } }); toast("已在浏览器里打开搜索"); }
      catch (err) { toast(err.message); }
      return;
    }
    const mk = $("#mk-" + el.dataset.i);
    if (!mk) { toast("原文已修改或未找到，请点“重新核对”"); return; }
    mk.scrollIntoView({ behavior: "smooth", block: "center" });
    mk.classList.add("flash"); setTimeout(() => mk.classList.remove("flash"), 1500);
  });
  $("#doc-recheck").addEventListener("click", () => runCheck(true));
  function markVerified(it) {
    openModal(`<h2>已核实，加入提法库</h2>
      <div class="hint">加入后，这条表述以后再出现会显示为“已核实”，不再让你查。</div>
      <div class="form-row"><label>表述</label><div class="field"><input type="text" id="vf-term" value="${esc(it.text)}"></div></div>
      <div class="form-row"><label>出处（可选）</label><div class="field"><input type="text" id="vf-note" placeholder="如：2014年2月27日中央网络安全和信息化领导小组第一次会议，人民网"></div></div>
      <button class="btn" id="vf-save">加入提法库</button><button class="btn gray" onclick="closeModal()">取消</button>`);
    $("#vf-save").addEventListener("click", async () => {
      const term = $("#vf-term").value.trim(), note = $("#vf-note").value.trim() || "已核实";
      if (!term) return;
      try {
        await api("/api/terms", { body: { term, status: "规范", note } });
        closeModal();
        S.checkItems.forEach(x => { if (x.type === "verify" && (x.text.includes(term) || term.includes(x.text))) {
          x.type = "verified"; x.level = "green"; x.message = "已核实（提法库）：" + note; } });
        toast("已加入提法库");
        runCheck(false);
      } catch (e) { alert(e.message); }
    });
  }
  $("#doc-copy").addEventListener("click", async () => {
    const text = [$("#doc-title").value, docText()].filter(Boolean).join("\n");
    toast(await copyText(text) ? "已复制全文" : "复制没有成功，请选中文字后按 Ctrl+C");
  });
  $("#doc-export").addEventListener("click", async () => {
    setStatus("#doc-status", "info", "正在生成 Word 文件……");
    try {
      const sp = S.form.doc_type === "讲话稿";
      const resp = await api("/api/export_docx", { body: { title: $("#doc-title").value, text: docText(),
        doc_type: S.form.doc_type, subtitle: sp ? $("#doc-subtitle").value : "", speaker: S.form.speaker || "", date: S.form.date || "" } });
      const name = ($("#doc-title").value.replace(/[\\/:*?"<>|\n]/g, "").slice(0, 60) || "材料") + ".docx";
      const msg = await saveBlob(await resp.blob(), name);
      setStatus("#doc-status", "ok", msg + (msg.startsWith("已取消") ? "" : "\n黄色高亮的是待补充和待核实的地方。"));
    } catch (e) { setStatus("#doc-status", "err", e.message); }
  });
  $("#doc-finalize").addEventListener("click", async () => {
    if (!confirm("确认这是人工审定后的定稿吗？存入后会作为“定稿”进入范文库，供以后参考。")) return;
    setStatus("#doc-status", "info", "正在存入范文库……");
    try {
      const d = await api("/api/finalize", { body: { form: S.form, outline: S.outline, title: $("#doc-title").value, text: docText() } });
      setStatus("#doc-status", "ok", d.created ? "已存为定稿入库，可在“范文库”里看到。" : "范文库里已有相同内容，已标记为定稿并记录本次写作。");
    } catch (e) { setStatus("#doc-status", "err", e.message); }
  });


  /* ---------- 写作历史（左侧列表，每篇材料一条） ---------- */
  let saveTimer = null, saving = Promise.resolve();
  function snapshot() {
    const msgs = $$("#chat-msgs .msg").map(el => el.classList.contains("user")
      ? { role: "user", html: el.querySelector(".bubble").innerHTML }
      : { role: "ai", html: el.querySelector(".msg-text").innerHTML, extra: el.querySelector(".msg-extra").innerHTML });
    const hasDoc = $("#doc-body").style.display !== "none";
    return {
      form: S.form, refs: S.refs, docIds: S.docIds, refsLoaded: S.refsLoaded, outline: S.outline, parts: S.parts,
      stage: S.stage, msgs, checkItems: S.checkItems,
      doc: hasDoc ? { title: $("#doc-title").value, subtitle: $("#doc-subtitle").value, texts: allTexts() } : null,
    };
  }
  function histTitle() {
    if (S.form && S.form.title) return S.form.title;
    const first = $("#chat-msgs .msg.user .bubble");
    return first ? first.textContent.trim().slice(0, 30) : "未命名材料";
  }
  function saveSoon() {
    if (!S.form && !$("#chat-msgs .msg")) return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flushSave, 1200);
  }
  function flushSave() {
    clearTimeout(saveTimer); saveTimer = null;
    if (!S.form && !$("#chat-msgs .msg")) return saving;
    const body = { id: S.wid || null, title: histTitle(), state: snapshot() };
    saving = saving.then(() => api("/api/writings/save", { body }).then(d => {
      const isNew = !S.wid; S.wid = d.id; if (isNew) loadHistory(); else markActive();
    }).catch(() => {}));
    return saving;
  }
  $("#wr-chat").addEventListener("input", saveSoon);

  function groupOf(t) {
    const d = new Date(t.replace(" ", "T")), now = new Date();
    const days = Math.floor((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
    return days <= 0 ? "今天" : days === 1 ? "昨天" : days < 7 ? "前 7 天" : days < 30 ? "前 30 天" : "更早";
  }
  async function loadHistory() {
    let list = [];
    try { list = (await api("/api/writings")).writings; } catch (e) { return; }
    let html = "", last = "";
    for (const w of list) {
      const g = groupOf(w.updated_at || w.created_at);
      if (g !== last) { html += `<div class="hist-group">${g}</div>`; last = g; }
      html += `<div class="hist-item" data-wid="${w.id}" title="${esc(w.title)}"><span class="hist-title">${esc(w.title)}</span>
        <span class="hist-ops"><b data-hrename="${w.id}" title="改名">✎</b><b data-hdel="${w.id}" title="删除">🗑</b></span></div>`;
    }
    $("#hist-list").innerHTML = html || '<div class="hint" style="padding:8px">还没有写作记录。写过的材料会自动保存在这里。</div>';
    markActive();
  }
  function markActive() { $$("#hist-list .hist-item").forEach(el => el.classList.toggle("active", +el.dataset.wid === S.wid)); }

  async function newWriting() {
    if (S.busy) { toast("请先等当前步骤完成，或点“停止”"); return; }
    await flushSave();
    resetState(); S.wid = null; showChat(false); markActive();
    $("#hero-input").value = ""; $("#hero-input").focus();
  }
  async function openWriting(wid) {
    if (S.busy) { toast("请先等当前步骤完成，或点“停止”"); return; }
    if (wid === S.wid) return;
    await flushSave();
    let w;
    try { w = await api("/api/writings/" + wid); } catch (e) { toast(e.message); return; }
    const st = w.state || {};
    resetState();
    Object.assign(S, { wid: w.id, form: st.form || null, refs: st.refs || [], docIds: st.docIds || [], refsLoaded: !!st.refsLoaded,
      outline: st.outline || "", parts: st.parts || [], stage: st.stage || "none", checkItems: st.checkItems || [] });
    showChat(true);
    for (const m of st.msgs || []) {
      const el = addMsg(m.role);
      if (m.role === "user") el.bubble.innerHTML = m.html; else {
        el.text.innerHTML = m.html; el.extra.innerHTML = m.extra || "";
        const redo = el.extra.querySelector('[data-act="outline"]');
        if (el.text.querySelector(".outline-body") && redo && !el.extra.querySelector('[data-act="copyoutline"]'))
          redo.insertAdjacentHTML("beforebegin", COPY_OUTLINE_BTN);
      }
    }
    if (S.form) renderChips();
    if (st.doc && S.parts.length) {
      buildDoc();
      $("#doc-title").value = st.doc.title || ""; $("#doc-subtitle").value = st.doc.subtitle || "";
      (st.doc.texts || []).forEach((t, i) => {
        const b = $("#dsec-text-" + i); if (b) b.innerHTML = fmtBlock(t);
        const stEl = $("#dsec-st-" + i); if (stEl) stEl.textContent = t ? "✔ " + t.length + " 字" : "未写";
      });
      if (S.checkItems.length || docText()) runCheck(false);
    }
    markActive(); scrollChat();
  }
  $("#hist-new").addEventListener("click", newWriting);
  $("#hist-list").addEventListener("click", async e => {
    const del = e.target.dataset && e.target.dataset.hdel, ren = e.target.dataset && e.target.dataset.hrename;
    if (del) {
      if (!confirm("删除这条写作记录？对话和全文都会删除，不能恢复。（已导出的 Word 不受影响）")) return;
      await api("/api/writings/" + del, { method: "DELETE" });
      if (+del === S.wid) { resetState(); S.wid = null; showChat(false); }
      loadHistory(); return;
    }
    if (ren) {
      const item = e.target.closest(".hist-item"), span = item.querySelector(".hist-title");
      const inp = document.createElement("input"); inp.type = "text"; inp.value = span.textContent; inp.className = "hist-rename";
      span.replaceWith(inp); inp.focus(); inp.select();
      const done = async ok => { if (ok && inp.value.trim()) await api(`/api/writings/${ren}/rename`, { body: { title: inp.value.trim() } }); loadHistory(); };
      inp.addEventListener("keydown", ev => { if (ev.key === "Enter" && !ev.isComposing) done(true); if (ev.key === "Escape") done(false); });
      inp.addEventListener("blur", () => done(true));
      return;
    }
    const item = e.target.closest(".hist-item");
    if (item && !e.target.closest("input")) openWriting(+item.dataset.wid);
  });

  return {
    onShow() {
      const cur = $("#w-doc_type").value;
      $("#w-doc_type").innerHTML = docTypeOptions(cur, '<option value="">自动识别</option>');
      $("#hero-examples").innerHTML = EXAMPLES.map(x => `<button>${esc(x)}</button>`).join("");
      $$("#hero-examples button").forEach(b => b.addEventListener("click", () => {
        $("#hero-input").value = b.textContent; $("#hero-input").focus();
      }));
      document.querySelector("main").classList.add("wide");
      loadHistory();
      if (!S.chatOn) setTimeout(() => $("#hero-input").focus(), 50);
    },
    onHide() { flushSave(); document.querySelector("main").classList.remove("wide"); },
    flush: () => flushSave(),
    busy: () => S.busy,
  };
})();

/* ============ 范文库 ============ */
App.pages.library = (() => {
  const drop = $("#drop-zone"), input = $("#imp-files");

  async function importFiles(files) {
    files = Array.from(files);
    if (!files.length) return;
    const box = $("#imp-results");
    box.innerHTML = "";
    let ok = 0, dup = 0, bad = 0;
    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      setStatus("#imp-status", "info", `正在导入第 ${i + 1}/${files.length} 个：${f.name}（自动识别标签需要几秒钟）`);
      let r;
      try {
        r = await api("/api/import", { body: f, raw: true, headers: {
          "X-Filename": encodeURIComponent(f.name), "X-Doc-Type": encodeURIComponent($("#imp-type").value),
          "X-Good": $("#imp-good").checked ? "1" : "0", "X-Final": $("#imp-final").checked ? "1" : "0" } });
      } catch (e) { r = { status: "error", file: f.name, message: e.message }; }
      if (r.status === "ok") ok++; else if (r.status === "duplicate") dup++; else bad++;
      const color = r.status === "ok" ? "#067647" : r.status === "duplicate" ? "#9a5b00" : "#a01818";
      box.insertAdjacentHTML("beforeend",
        `<div style="color:${color}">${r.status === "ok" ? "✔" : r.status === "duplicate" ? "⚠" : "✘"} ${esc(f.name)}：${esc(r.message)}</div>`);
    }
    setStatus("#imp-status", bad ? "err" : "ok", `导入完成：成功 ${ok} 个，重复 ${dup} 个，失败 ${bad} 个。`);
    input.value = "";
    load();
  }
  drop.addEventListener("click", () => input.click());
  input.addEventListener("change", () => importFiles(input.files));
  enableFileDrop(drop, importFiles, "松开即可导入");

  async function load() {
    const qs = new URLSearchParams({ doc_type: $("#lib-type").value, year: $("#lib-year").value,
      flag: $("#lib-flag").value, q: $("#lib-q").value.trim() });
    try {
      const d = await api("/api/docs?" + qs);
      $("#lib-count").textContent = `（共 ${d.docs.length} 篇）`;
      $("#lib-tbody").innerHTML = d.docs.map(x => `<tr>
        <td><a href="javascript:void(0)" data-view="${x.id}">${esc(x.title)}</a><div class="hint">${esc(x.summary || "").slice(0, 70)}</div></td>
        <td>${esc(x.doc_type)}</td><td>${x.year || "—"}</td>
        <td>${x.is_good ? '<span class="tag good">好稿</span>' : ""}${x.is_final ? '<span class="tag final">定稿</span>' : ""}</td>
        <td><button class="btn gray small" data-view="${x.id}">查看原文</button><button class="btn gray small" data-edit="${x.id}">改标签</button><button class="btn gray small" data-del="${x.id}">删除</button></td>
      </tr>`).join("") || '<tr><td colspan="5" class="muted">还没有稿子。请在上方导入本单位的历史材料。</td></tr>';
      setStatus("#lib-status");
    } catch (e) { setStatus("#lib-status", "err", e.message); }
  }

  async function view(id) {
    const d = await api("/api/docs/" + id);
    openModal(`<h2>${esc(d.title)}</h2><div class="hint">${esc(d.doc_type)} · ${d.year || "年份未知"} · ${esc(d.occasion || "")} · 来源文件：${esc(d.source_file || "")}</div>
      <div class="hint">切分结果：${d.chunks.map(c => esc(c.section_path) + "（" + c.chars + "字）").join("；")}</div>
      <pre>${esc(d.full_text)}</pre><button class="btn" onclick="closeModal()">关闭</button>`);
  }

  async function edit(id) {
    const d = await api("/api/docs/" + id);
    openModal(`<h2>修改标签</h2>
      <div class="form-row"><label>标题</label><div class="field"><input type="text" id="ed-title" value="${esc(d.title)}"></div></div>
      <div class="form-row"><label>材料类型</label><div class="field"><select id="ed-type">${docTypeOptions(d.doc_type)}</select></div></div>
      <div class="form-row"><label>年份</label><div class="field"><input type="number" id="ed-year" value="${d.year || ""}" style="width:120px"></div></div>
      <div class="form-row"><label>场合</label><div class="field"><input type="text" id="ed-occasion" value="${esc(d.occasion || "")}"></div></div>
      <div class="form-row"><label>主题</label><div class="field"><input type="text" id="ed-topic" value="${esc(d.topic || "")}"></div></div>
      <div class="form-row"><label>摘要</label><div class="field"><textarea id="ed-summary" rows="3">${esc(d.summary || "")}</textarea></div></div>
      <div class="form-row"><label>标记</label><div class="field"><label><input type="checkbox" id="ed-good" ${d.is_good ? "checked" : ""}> 好稿</label>
        &nbsp;&nbsp;<label><input type="checkbox" id="ed-final" ${d.is_final ? "checked" : ""}> 定稿</label></div></div>
      <button class="btn" id="ed-save">保存</button><button class="btn gray" onclick="closeModal()">取消</button>`);
    $("#ed-save").addEventListener("click", async () => {
      try {
        await api("/api/docs/" + id, { body: { title: $("#ed-title").value, doc_type: $("#ed-type").value,
          year: $("#ed-year").value, occasion: $("#ed-occasion").value, topic: $("#ed-topic").value,
          summary: $("#ed-summary").value, is_good: $("#ed-good").checked, is_final: $("#ed-final").checked } });
        closeModal(); toast("已保存"); load();
      } catch (e) { alert(e.message); }
    });
  }

  $("#lib-tbody").addEventListener("click", async e => {
    const t = e.target;
    try {
      if (t.dataset.view) await view(t.dataset.view);
      else if (t.dataset.edit) await edit(t.dataset.edit);
      else if (t.dataset.del) {
        if (!confirm("确定从范文库删除这篇稿子吗？删除后不能恢复。")) return;
        await api("/api/docs/" + t.dataset.del, { method: "DELETE" });
        toast("已删除"); load();
      }
    } catch (err) { setStatus("#lib-status", "err", err.message); }
  });
  $("#lib-search").addEventListener("click", load);
  $("#lib-q").addEventListener("keydown", e => { if (e.key === "Enter") load(); });
  $("#lib-export-jsonl").addEventListener("click", () => downloadFrom("/api/export_jsonl", "训练数据.jsonl", "#lib-status"));

  return {
    onShow() {
      $("#imp-type").innerHTML = docTypeOptions("", '<option value="自动识别">自动识别</option>');
      const cur = $("#lib-type").value;
      $("#lib-type").innerHTML = docTypeOptions(cur, '<option value="">全部类型</option>');
      load();
    },
  };
})();

/* ============ 风格卡 ============ */
App.pages.style = (() => {
  let cards = [], minSamples = 5, handle = null;
  function cur() { return cards.find(c => c.doc_type === $("#sc-type").value); }
  function show() {
    const c = cur();
    if (!c) return;
    $("#sc-content").value = c.content;
    $("#sc-info").textContent = `范文库中有 ${c.samples} 篇` + (c.updated_at ? `，上次更新：${c.updated_at.replace("T", " ")}` : "，尚未生成");
    $("#sc-generate").textContent = c.content ? "重新生成风格卡" : "生成风格卡";
    if (c.samples === 0) setStatus("#sc-warn", "err", "范文库里还没有这类稿子，无法生成。请先到“范文库”导入。");
    else if (c.samples < minSamples) setStatus("#sc-warn", "err", "样本太少，风格卡仅供参考（建议至少导入 " + minSamples + " 篇）。");
    else setStatus("#sc-warn");
    setStatus("#sc-status");
  }
  async function load() {
    const d = await api("/api/stylecards");
    cards = d.cards; minSamples = d.min_samples;
    const sel = $("#sc-type").value;
    $("#sc-type").innerHTML = cards.map(c => `<option${c.doc_type === sel ? " selected" : ""}>${esc(c.doc_type)}</option>`).join("");
    show();
  }
  $("#sc-type").addEventListener("change", show);
  $("#sc-save").addEventListener("click", async () => {
    try {
      await api("/api/stylecards/save", { body: { doc_type: $("#sc-type").value, content: $("#sc-content").value } });
      setStatus("#sc-status", "ok", "已保存。"); await load();
    } catch (e) { setStatus("#sc-status", "err", e.message); }
  });
  $("#sc-generate").addEventListener("click", () => {
    const c = cur();
    if (c && c.content && !confirm("重新生成会覆盖现在的风格卡（包括手动修改），确定吗？")) return;
    const ta = $("#sc-content");
    ta.value = "";
    setStatus("#sc-status", "info", "正在生成风格卡，约需半分钟到一分钟……");
    $("#sc-stop").style.display = ""; $("#sc-generate").disabled = true;
    handle = streamApi("/api/stylecards/generate", { doc_type: $("#sc-type").value }, o => {
      if (o.stage) setStatus("#sc-status", "info", o.stage);
      if (o.t) { ta.value += o.t; ta.scrollTop = ta.scrollHeight; }
      if (o.done) ta.value = o.text;
    });
    handle.promise.then(async r => {
      if (r.aborted) { setStatus("#sc-status", "err", "已停止，未保存。"); return; }
      const keep = ta.value;
      await load(); ta.value = keep;
      setStatus("#sc-status", "ok", "风格卡已生成并保存。可以直接修改后点“保存修改”。");
    }).catch(e => setStatus("#sc-status", "err", e.message))
      .finally(() => { $("#sc-stop").style.display = "none"; $("#sc-generate").disabled = false; handle = null; });
  });
  $("#sc-stop").addEventListener("click", () => handle && handle.abort());
  return { onShow: () => load().catch(e => setStatus("#sc-status", "err", e.message)) };
})();

/* ============ 提法库 ============ */
App.pages.terms = (() => {
  let list = [];
  function clearForm() { ["id", "term", "replacement", "note"].forEach(k => $("#tm-" + k).value = ""); $("#tm-status").value = "过时"; }
  async function load() {
    try {
      const d = await api("/api/terms?q=" + encodeURIComponent($("#tm-q").value.trim()));
      list = d.terms;
      $("#tm-count").textContent = `共 ${list.length} 条`;
      $("#tm-tbody").innerHTML = list.map(t => `<tr><td>${esc(t.term)}</td>
        <td>${t.status === "过时" ? '<span class="warn">过时</span>' : "规范"}</td><td>${esc(t.replacement || "")}</td><td>${esc(t.note || "")}</td>
        <td><button class="btn gray small" data-edit="${t.id}">修改</button><button class="btn gray small" data-del="${t.id}">删除</button></td></tr>`).join("")
        || '<tr><td colspan="5" class="muted">还没有提法。可在上方逐条添加或批量导入。</td></tr>';
    } catch (e) { setStatus("#tm-status-box", "err", e.message); }
  }
  $("#tm-save").addEventListener("click", async () => {
    try {
      await api("/api/terms", { body: { id: $("#tm-id").value, term: $("#tm-term").value, status: $("#tm-status").value,
        replacement: $("#tm-replacement").value, note: $("#tm-note").value } });
      clearForm(); setStatus("#tm-status-box", "ok", "已保存。"); load();
    } catch (e) { setStatus("#tm-status-box", "err", e.message); }
  });
  $("#tm-clear").addEventListener("click", clearForm);
  $("#tm-tbody").addEventListener("click", async e => {
    const id = e.target.dataset.edit || e.target.dataset.del;
    if (!id) return;
    if (e.target.dataset.edit) {
      const t = list.find(x => String(x.id) === id);
      $("#tm-id").value = t.id; $("#tm-term").value = t.term; $("#tm-status").value = t.status;
      $("#tm-replacement").value = t.replacement || ""; $("#tm-note").value = t.note || "";
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else if (confirm("确定删除这条提法吗？")) {
      try { await api("/api/terms/" + id, { method: "DELETE" }); load(); }
      catch (err) { setStatus("#tm-status-box", "err", err.message); }
    }
  });
  $("#tm-import-btn").addEventListener("click", () => $("#tm-file").click());
  $("#tm-file").addEventListener("change", async () => {
    const f = $("#tm-file").files[0];
    if (!f) return;
    setStatus("#tm-status-box", "info", "正在导入……");
    try {
      const d = await api("/api/terms/import", { body: f, raw: true, headers: { "X-Filename": encodeURIComponent(f.name) } });
      setStatus("#tm-status-box", "ok", `导入完成：${d.added} 条（同名提法会被更新），跳过 ${d.skipped} 行。`);
      load();
    } catch (e) { setStatus("#tm-status-box", "err", e.message); }
    $("#tm-file").value = "";
  });
  $("#tm-search").addEventListener("click", load);
  $("#tm-q").addEventListener("keydown", e => { if (e.key === "Enter") load(); });
  return { onShow: load };
})();

/* ---- 导出训练数据（范文库页） ---- */
async function downloadFrom(path, filename, statusEl) {
  try {
    const resp = await api(path);
    setStatus(statusEl, "ok", await saveBlob(await resp.blob(), filename));
  } catch (e) { setStatus(statusEl, "err", e.message); }
}

/* ============ 用量统计 ============ */
App.usage = (() => {
  const fmt = n => n >= 10000 ? (n / 10000).toFixed(1) + " 万" : String(n);
  async function load() {
    try {
      const d = await api("/api/usage?days=7");
      const t = d.total, td = d.today;
      if (!t.calls) { $("#usage-box").innerHTML = '<div class="hint">近 7 天还没有调用记录。</div>'; return; }
      const pct = x => x.in ? Math.round(x.hit / x.in * 100) + "%" : "—";
      $("#usage-box").innerHTML = `<div>今天：${td.calls} 次，输入 ${fmt(td.in)}（缓存命中 ${pct(td)}），输出 ${fmt(td.out)}；
        近 7 天：${t.calls} 次，输入 ${fmt(t.in)}（缓存命中 ${pct(t)}），输出 ${fmt(t.out)}</div>
        <table class="list" style="margin-top:6px;max-width:720px"><thead><tr><th>用途</th><th class="right">次数</th><th class="right">输入</th>
        <th class="right">其中缓存命中</th><th class="right">输出</th></tr></thead><tbody>` +
        d.tasks.map(r => `<tr><td>${esc(r.task)}</td><td class="right">${r.calls}</td><td class="right">${fmt(r.in)}</td>
          <td class="right">${fmt(r.hit)}（${pct(r)}）</td><td class="right">${fmt(r.out)}</td></tr>`).join("") + "</tbody></table>";
    } catch (e) { $("#usage-box").textContent = e.message; }
  }
  $("#usage-refresh").addEventListener("click", load);
  $("#usage-clear").addEventListener("click", async () => {
    if (!confirm("清空用量统计？只清统计记录，不影响其他数据。")) return;
    await api("/api/usage/clear", { body: {} }); load();
  });
  return { load };
})();

/* ============ 版本与更新 ============ */
App.update = (() => {
  let info = null, timer = null;
  const fmtMB = n => (n / 1048576).toFixed(1) + " MB";
  const today = () => new Date().toLocaleDateString("sv");       // 2026-12-23
  const btn = (id, on) => { $(id).style.display = on ? "" : "none"; };

  async function check(quiet) {
    if (!quiet) setStatus("#upd-status", "info", "正在连接 GitHub 检查更新……");
    let d;
    try { d = await api("/api/update/check"); } catch (e) { if (!quiet) setStatus("#upd-status", "err", e.message); return null; }
    info = d;
    if (!d.ok) { if (!quiet) setStatus("#upd-status", "err", d.message); return d; }
    if (!d.has_update) { if (!quiet) setStatus("#upd-status", "ok", d.message); $("#upd-box").style.display = "none"; return d; }
    const r = d.release;
    setStatus("#upd-status", "ok", `发现新版本 ${r.tag}（安装包 ${fmtMB(r.asset.size)}）` +
      (d.can_apply ? "" : "\n当前是源码运行，不能自动安装，请用 git pull 更新。"));
    $("#upd-notes").textContent = r.notes ? "更新内容：\n" + r.notes : "";
    $("#upd-box").style.display = "";
    $("#upd-go").style.display = d.can_apply ? "" : "none";
    $("#update-banner").innerHTML = `发现新版本 ${esc(r.tag)}<a id="upd-banner-go">去更新</a>`;
    $("#update-banner").style.display = "";
    return d;
  }

  /* ---------- 更新弹窗：下载、安装都在这里完成 ---------- */
  function openPop() {
    const r = info.release;
    $("#upd-pop-title").textContent = "发现新版本 " + r.tag;
    $("#upd-pop-sub").textContent = `当前版本 ${info.current}，安装包 ${fmtMB(r.asset.size)}。` +
      (info.forced ? "这个版本需要更新后才能继续使用。" : "");
    $("#upd-pop-notes").textContent = r.notes || "修复问题，改进使用体验。";
    $("#upd-bar").style.display = "none"; setStatus("#upd-pop-status");
    btn("#upd-pop-go", true); $("#upd-pop-go").textContent = "立即更新";
    btn("#upd-pop-later", !info.forced); btn("#upd-pop-skip", false);
    $("#upd-pop").classList.add("show");
  }
  function closePop() { $("#upd-pop").classList.remove("show"); }
  function fail(msg) {
    clearInterval(timer); timer = null;
    setStatus("#upd-pop-status", "err", msg);
    $("#upd-bar").style.display = "none";
    btn("#upd-pop-go", true); $("#upd-pop-go").textContent = "重试";
    // 必须更新但下不下来（如连不上 GitHub）时也要能继续用，不能把人锁在外面
    btn("#upd-pop-later", !info.forced); btn("#upd-pop-skip", info.forced);
  }
  async function poll() {
    const s = await api("/api/update/status");
    if (s.total) {
      $("#upd-bar").style.display = "";
      $("#upd-bar-in").style.width = Math.min(100, s.done / s.total * 100).toFixed(1) + "%";
    }
    if (s.phase === "downloading") { setStatus("#upd-pop-status", "info", `正在下载 ${fmtMB(s.done)} / ${fmtMB(s.total || 0)}`); return; }
    if (!timer) return;                       // 上一次查询已经处理过结果
    clearInterval(timer); timer = null;
    if (s.phase === "error") { fail(s.message); return; }
    if (s.phase === "ready") {
      setStatus("#upd-pop-status", "info", "下载完成，正在保存写作内容……");
      if (App.pages.write.flush) await App.pages.write.flush();
      await api("/api/update/apply", { body: {} });
      setStatus("#upd-pop-status", "info", "正在安装，程序会自动关闭再重新打开，大约需要一分钟，请不要手动打开。");
    }
  }
  async function go() {
    if (App.pages.write.busy && App.pages.write.busy()) { toast("正在写作，请等写完或点“停止”后再更新"); return; }
    btn("#upd-pop-go", false); btn("#upd-pop-later", false); btn("#upd-pop-skip", false);
    setStatus("#upd-pop-status", "info", "正在连接 GitHub 下载……");
    try {
      const st = await api("/api/update/status");
      if (st.phase !== "ready") await api("/api/update/download", { body: {} });
      timer = setInterval(() => poll().catch(e => fail(e.message)), 700);
    } catch (e) { fail(e.message); }
  }
  $("#upd-pop-go").addEventListener("click", go);
  $("#upd-pop-later").addEventListener("click", () => {
    localStorage.setItem("xcl-upd-later", info.release.tag + "|" + today());        // 这一版今天不再弹
    closePop();
  });
  $("#upd-pop-skip").addEventListener("click", closePop);

  /* 打开软件时检查；正在写作就等写完再弹 */
  async function autoCheck() {
    const d = await check(true);
    if (!d || !d.ok || !d.has_update || !d.can_apply) return;
    if (!d.forced && localStorage.getItem("xcl-upd-later") === d.release.tag + "|" + today()) return;
    const show = () => {
      if (App.pages.write.busy && App.pages.write.busy()) { setTimeout(show, 5000); return; }
      openPop();
    };
    show();
  }

  $("#upd-check").addEventListener("click", () => check(false));
  $("#upd-go").addEventListener("click", () => { openPop(); go(); });
  document.addEventListener("click", e => {
    if (e.target.id !== "upd-banner-go") return;
    if (info && info.can_apply) openPop(); else showPage("settings");
  });
  $("#upd-auto").addEventListener("change", () => localStorage.setItem("xcl-upd-auto", $("#upd-auto").checked ? "1" : "0"));
  return {
    init(cfgResp) {
      $("#upd-current").textContent = cfgResp.version;
      $("#upd-auto").checked = localStorage.getItem("xcl-upd-auto") !== "0";
      if ($("#upd-auto").checked) setTimeout(autoCheck, 1500);
    },
  };
})();

/* ============ 退出（浏览器模式） ============ */
$("#btn-quit").addEventListener("click", async () => {
  if (!confirm("确定退出写材料助手吗？没导出的内容会丢失。")) return;
  try { await api("/api/quit", { body: {} }); } catch (e) {}
  document.body.innerHTML = '<div style="padding:60px;text-align:center;font-size:20px">写材料助手已退出，可以关闭这个页面了。</div>';
});

/* ============ 启动 ============ */
(async () => {
  try {
    const d = await App.pages.settings.load();
    App.update.init(d);
    showPage(d.has_key ? "write" : "settings");
  } catch (e) {
    document.querySelector("main").innerHTML = '<div class="card danger-box">' + esc(e.message) + "</div>";
  }
})();
