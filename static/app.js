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

function toast(text) {
  const t = $("#toast"); t.textContent = text; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), 2500);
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

/* ============ 页面切换 ============ */
function showPage(name) {
  $$("nav.tabs button").forEach(b => b.classList.toggle("active", b.dataset.page === name));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + name));
  const pg = App.pages[name];
  if (pg && pg.onShow) pg.onShow();
}
$$("nav.tabs button").forEach(b => b.addEventListener("click", () => showPage(b.dataset.page)));

/* ============ 设置页 ============ */
App.pages.settings = (() => {
  const fields = ["base_url", "api_key", "model_write", "model_fast", "disable_thinking", "temperature",
    "font_scheme", "line_spacing_pt", "recent_years", "heading3_bold", "doc_types"];
  let presets = {};

  function fill(cfg) {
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
    async load() {
      const d = await api("/api/config");
      App.config = d.config; presets = d.presets;
      fill(d.config); renderPresets();
      $("#key-missing").style.display = d.has_key ? "none" : "block";
      return d;
    },
  };
})();

/* ============ 写材料 ============ */
App.pages.write = (() => {
  const S = { form: null, results: [], docIds: [], outline: "", parsed: null, written: [], handle: null,
              stopped: false, checkItems: [] };

  function setStep(n) {
    $$("#w-steps span").forEach((s, i) => { s.className = i + 1 < n ? "done" : i + 1 === n ? "active" : ""; });
    for (let i = 1; i <= 5; i++) $("#w-step" + i).style.display = i <= n ? "" : "none";
    const el = $("#w-step" + n);
    if (n > 1) setTimeout(() => el.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  }
  function readForm() {
    return { doc_type: $("#w-doc_type").value, title: $("#w-title").value.trim(), occasion: $("#w-occasion").value.trim(),
      speaker: $("#w-speaker").value.trim(), date: $("#w-date").value.trim(), word_count: $("#w-word_count").value || 3000,
      materials: $("#w-materials").value.trim(), requirements: $("#w-requirements").value.trim() };
  }
  function toggleSpeech() {
    const sp = $("#w-doc_type").value === "讲话稿";
    $("#w-speaker-row").style.display = sp ? "" : "none";
    $("#w-subtitle-row").style.display = sp ? "" : "none";
  }
  $("#w-doc_type").addEventListener("change", toggleSpeech);

  /* ---- ② 找范文 ---- */
  $("#w-go-search").addEventListener("click", async () => {
    const f = readForm();
    if (!f.title) { setStatus("#w-status1", "err", "请先填写“标题或主题”。"); return; }
    if (!App.config.api_key) { setStatus("#w-status1", "err", "还没有填写密钥，请先到“设置”页填写。"); return; }
    S.form = f;
    setStatus("#w-status1", "info", "正在范文库里查找相似的稿子……");
    try {
      const d = await api("/api/search", { body: f });
      S.results = d.results;
      setStatus("#w-status1");
      renderResults();
      setStep(2);
    } catch (e) { setStatus("#w-status1", "err", e.message); }
  });
  function renderResults() {
    const box = $("#w-results");
    if (!S.results.length) {
      box.innerHTML = '<div class="status show info" style="display:block">范文库里没有找到相关稿子，将不参考范文直接生成。建议先到“范文库”导入本单位历史材料。</div>';
      return;
    }
    box.innerHTML = S.results.map((r, i) => `<label class="result-item">
      <input type="checkbox" data-id="${r.doc_id}" checked>
      <div><b>${esc(r.title)}</b> ${r.same_type ? "" : '<span class="tag other">非同类</span>'}
        ${r.is_good ? '<span class="tag good">好稿</span>' : ""}${r.is_final ? '<span class="tag final">定稿</span>' : ""}
        <div class="meta">${esc(r.doc_type)} · ${r.year || "年份未知"} · 得分 ${r.score}</div>
        <div class="hint">${esc(r.summary || "").slice(0, 120)}</div></div></label>`).join("");
  }
  $("#w-back1").addEventListener("click", () => setStep(1));

  /* ---- ③ 提纲 ---- */
  function startOutline() {
    S.docIds = $$("#w-results input[type=checkbox]").filter(x => x.checked).map(x => +x.dataset.id);
    setStep(3);
    const ta = $("#w-outline");
    ta.value = "";
    setStatus("#w-status3", "info", "正在生成提纲，文字会陆续出现……");
    $("#w-stop-outline").style.display = "";
    $("#w-go-write").disabled = true;
    S.handle = streamApi("/api/outline", { form: S.form, doc_ids: S.docIds }, o => {
      if (o.t) { ta.value += o.t; ta.scrollTop = ta.scrollHeight; }
      if (o.done) ta.value = o.text;
    });
    S.handle.promise.then(r => {
      setStatus("#w-status3", r.aborted ? "err" : "ok", r.aborted ? "已停止。可以手动补全提纲，或点“重新生成提纲”。" : "提纲已生成。请检查修改，然后点“下一步”。");
    }).catch(e => setStatus("#w-status3", "err", e.message))
      .finally(() => { $("#w-stop-outline").style.display = "none"; $("#w-go-write").disabled = false; S.handle = null; });
  }
  $("#w-go-outline").addEventListener("click", startOutline);
  $("#w-redo-outline").addEventListener("click", startOutline);
  $("#w-stop-outline").addEventListener("click", () => S.handle && S.handle.abort());

  /* ---- ④ 分段写 ---- */
  $("#w-go-write").addEventListener("click", async () => {
    S.outline = $("#w-outline").value.trim();
    if (!S.outline) { setStatus("#w-status3", "err", "提纲是空的。"); return; }
    try {
      S.parsed = await api("/api/parse_outline", { body: { outline: S.outline, form: S.form } });
    } catch (e) { setStatus("#w-status3", "err", e.message); return; }
    if (S.parsed.parts.length <= 2) {
      setStatus("#w-status3", "err", "提纲里没有找到“一、”“二、”这样的一级标题，请修改提纲后再试。"); return;
    }
    S.written = S.parsed.parts.map(() => "");
    S.done = S.parsed.parts.map(() => false);
    $("#w-sections").innerHTML = S.parsed.parts.map((p, i) => `<div class="section-block" id="w-sec-${i}">
      <div class="sec-head"><span>${esc(p.name)} <span class="hint">（约 ${p.words} 字）</span> <span class="hint" id="w-sec-st-${i}">等待中</span></span>
        <button class="btn gray small" data-rewrite="${i}">重写这部分</button></div>
      <div class="sec-text" id="w-sec-text-${i}" contenteditable="true"></div></div>`).join("");
    $("#w-go-check").style.display = "none";
    setStep(4);
    writeFrom(0);
  });

  function writeOne(i) {
    return new Promise((resolve, reject) => {
      const box = $("#w-sec-text-" + i);
      box.textContent = "";
      $("#w-sec-st-" + i).textContent = "正在写……";
      $("#w-stop").style.display = "";
      const finish = () => { S.handle = null; if (!S.batch) $("#w-stop").style.display = "none"; };
      $("#w-sec-" + i).scrollIntoView({ behavior: "smooth", block: "nearest" });
      collectWritten();
      S.handle = streamApi("/api/section", { form: S.form, outline: S.outline, part_index: i,
        written: S.written, doc_ids: S.docIds }, o => {
        if (o.stage) setStatus("#w-status4", "info", o.stage);
        if (o.t) box.textContent += o.t;
        if (o.done) box.textContent = o.text;
      });
      S.handle.promise.then(r => {
        finish();
        if (r.aborted) { $("#w-sec-st-" + i).textContent = "已停止（保留了已写内容）"; resolve(false); return; }
        S.written[i] = box.innerText.trim();
        S.done[i] = true;
        $("#w-sec-st-" + i).textContent = "✔ 已完成（" + S.written[i].length + " 字）";
        resolve(true);
      }).catch(e => { finish(); $("#w-sec-st-" + i).textContent = "出错"; reject(e); });
    });
  }
  function collectWritten() {
    S.parsed.parts.forEach((p, i) => { const b = $("#w-sec-text-" + i); if (b) S.written[i] = b.innerText.trim(); });
  }
  async function writeFrom(start) {
    S.stopped = false; S.batch = true;
    $("#w-stop").style.display = ""; $("#w-continue").style.display = "none";
    const n = S.parsed.parts.length;
    for (let i = start; i < n; i++) {
      if (S.done[i]) continue;
      $("#w-progress").textContent = `第 ${i + 1}/${n} 部分`;
      let ok;
      try { ok = await writeOne(i); }
      catch (e) { setStatus("#w-status4", "err", e.message + "\n可以点“继续写剩下的部分”重试。"); ok = false; }
      if (!ok || S.stopped) {
        S.batch = false;
        $("#w-stop").style.display = "none"; $("#w-continue").style.display = "";
        if (S.stopped) setStatus("#w-status4", "err", "已停止。可以点“继续写剩下的部分”。");
        return;
      }
    }
    $("#w-progress").textContent = "";
    S.batch = false;
    $("#w-stop").style.display = "none";
    setStatus("#w-status4", "ok", "全部写完。正在合成全文并自动核对……");
    $("#w-go-check").style.display = "";
    goCheck();
  }
  $("#w-stop").addEventListener("click", () => { S.stopped = true; if (S.handle) S.handle.abort(); });
  $("#w-continue").addEventListener("click", () => {
    collectWritten();
    const from = S.done.findIndex(t => !t);
    writeFrom(from < 0 ? S.parsed.parts.length : from);
  });
  $("#w-sections").addEventListener("click", async e => {
    const i = e.target.dataset.rewrite;
    if (i === undefined) return;
    if (S.handle) { toast("请等当前部分写完，或先点“停止”"); return; }
    try {
      const ok = await writeOne(+i);
      setStatus("#w-status4", ok ? "ok" : "err", ok ? "这部分已重写。" : "已停止。");
      if (ok && $("#w-step5").style.display !== "none" &&
          confirm("这部分已重写。要更新到下方全文编辑区吗？（会覆盖在编辑区里的手动修改）")) goCheck();
    } catch (err) { setStatus("#w-status4", "err", err.message); }
  });
  $("#w-go-check").addEventListener("click", goCheck);

  /* ---- ⑤ 核对、编辑、导出 ---- */
  function goCheck() {
    collectWritten();
    $("#w-final-title").value = S.parsed.title || S.form.title;
    if (S.form.doc_type === "讲话稿" && !$("#w-subtitle").value && S.form.occasion)
      $("#w-subtitle").value = "——在" + S.form.occasion.split(/[，,]/)[0] + "上的讲话";
    renderEditor(S.written.filter(Boolean).join("\n"), []);
    setStep(5);
    runCheck();
  }
  function editorText() { return $("#w-editor").innerText.replace(/\n{2,}/g, "\n").trim(); }

  function renderEditor(text, items) {
    const ranges = [];
    items.forEach((it, idx) => {
      if (it.start == null) return;
      if (ranges.some(r => it.start < r.end && it.end > r.start)) return;   // 重叠的只标一个
      ranges.push({ start: it.start, end: it.end, idx, cls: { red: "outdated", yellow: "number", orange: "placeholder", blue: "verify" }[it.level] });
    });
    ranges.sort((a, b) => a.start - b.start);
    let html = "", pos = 0;
    for (const r of ranges) {
      html += esc(text.slice(pos, r.start)) + `<mark class="${r.cls}" id="w-mark-${r.idx}" title="${esc(items[r.idx].message)}">` + esc(text.slice(r.start, r.end)) + "</mark>";
      pos = r.end;
    }
    html += esc(text.slice(pos));
    $("#w-editor").innerHTML = html;
  }

  async function runCheck() {
    const text = editorText();
    if (!text) { setStatus("#w-check-status", "err", "全文是空的。"); return; }
    setStatus("#w-check-status", "info", "正在核对（本地比对提法和数字，并请模型列出需核实的表述）……");
    $("#w-check-list").innerHTML = "";
    try {
      const d = await api("/api/check", { body: { text } });
      S.checkItems = d.items;
      renderEditor(text, d.items);
      const s = d.summary;
      setStatus("#w-check-status", d.note ? "err" : "ok",
        (d.note ? d.note + "\n" : "") + `过时提法 ${s.outdated} 处，待补充/待核实引用 ${s.placeholder} 处，需人工核实 ${s.verify} 处，数字日期 ${s.number} 处。`);
      $("#w-check-list").innerHTML = d.items.map((it, i) => `<div class="check-item ${it.level}" data-i="${i}">
        <b>${esc(it.text)}</b><div class="hint">${esc(it.message)}${it.start == null ? "（原文中未找到）" : ""}</div></div>`).join("")
        || '<div class="hint">没有发现问题。仍请人工通读审定。</div>';
    } catch (e) { setStatus("#w-check-status", "err", e.message); }
  }
  $("#w-check-list").addEventListener("click", e => {
    const el = e.target.closest(".check-item");
    if (!el) return;
    const m = $("#w-mark-" + el.dataset.i);
    if (!m) { toast("原文已修改或未找到，请点“重新核对”"); return; }
    m.scrollIntoView({ behavior: "smooth", block: "center" });
    m.classList.add("flash"); setTimeout(() => m.classList.remove("flash"), 1500);
  });
  $("#w-recheck").addEventListener("click", runCheck);

  $("#w-copy").addEventListener("click", async () => {
    const text = [$("#w-final-title").value, editorText()].filter(Boolean).join("\n");
    try { await navigator.clipboard.writeText(text); }
    catch (e) {
      const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta);
      ta.select(); document.execCommand("copy"); ta.remove();
    }
    toast("已复制全文");
  });
  $("#w-export").addEventListener("click", async () => {
    setStatus("#w-status5", "info", "正在生成 Word 文件……");
    try {
      const resp = await api("/api/export_docx", { body: { title: $("#w-final-title").value, text: editorText(),
        doc_type: S.form.doc_type, subtitle: S.form.doc_type === "讲话稿" ? $("#w-subtitle").value : "",
        speaker: S.form.speaker, date: S.form.date } });
      const blob = await resp.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = ($("#w-final-title").value.replace(/[\\/:*?"<>|\n]/g, "").slice(0, 60) || "材料") + ".docx";
      document.body.appendChild(a); a.click(); a.remove();
      setStatus("#w-status5", "ok", "Word 已生成，在浏览器的“下载”里。黄色高亮的是待补充和待核实的地方。");
    } catch (e) { setStatus("#w-status5", "err", e.message); }
  });

  App.writeState = S;
  App.writeEditorText = editorText;

  return {
    onShow() {
      const cur = $("#w-doc_type").value;
      $("#w-doc_type").innerHTML = docTypeOptions(cur || "讲话稿");
      toggleSpeech();
    },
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
  drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("over"); importFiles(e.dataTransfer.files); });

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

/* ---- 定稿回库（写材料页 ⑤） ---- */
$("#w-finalize").addEventListener("click", async () => {
  const S = App.writeState;
  if (!confirm("确认这是人工审定后的定稿吗？存入后会作为“定稿”进入范文库，供以后参考。")) return;
  setStatus("#w-status5", "info", "正在存入范文库……");
  try {
    const d = await api("/api/finalize", { body: { form: S.form, outline: S.outline,
      title: $("#w-final-title").value, text: App.writeEditorText() } });
    setStatus("#w-status5", "ok", d.created ? "已存为定稿入库，可在“范文库”里看到。" : "范文库里已有相同内容，已标记为定稿并记录本次写作。");
  } catch (e) { setStatus("#w-status5", "err", e.message); }
});

/* ---- 导出训练数据（范文库页） ---- */
async function downloadFrom(path, filename, statusEl) {
  try {
    const resp = await api(path);
    const blob = await resp.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    setStatus(statusEl, "ok", "已导出，在浏览器的“下载”里。");
  } catch (e) { setStatus(statusEl, "err", e.message); }
}

/* ============ 启动 ============ */
(async () => {
  try {
    const d = await App.pages.settings.load();
    showPage(d.has_key ? "write" : "settings");
  } catch (e) {
    document.querySelector("main").innerHTML = '<div class="card danger-box">' + esc(e.message) + "</div>";
  }
})();
