const $ = (id) => document.getElementById(id);
const api = async (url, opt) => {
  const r = await fetch(url, opt);
  if (!r.ok) { let t = await r.text(); try { t = JSON.parse(t).detail || t; } catch (e) {} throw new Error(t); }
  return r.json();
};
const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtEta = (s) => (s == null ? "" : s >= 3600 ? `${Math.floor(s / 3600)}時${Math.floor((s % 3600) / 60)}分` : s >= 60 ? `${Math.floor(s / 60)}分${s % 60}秒` : `${s}秒`);
/** Singleton Skip 可能留下 aesthetic=null；排序/顯示回退 tech/local → 拍攝時間。 */
const scoreKey = (i) => {
  const aes = i.aesthetic;
  if (aes != null && aes >= 0) return aes;
  if (i.tech_score != null) return i.tech_score;
  if (i.local_score != null) return i.local_score;
  return i.ts ?? i.mtime ?? 0;
};
const fmtAes = (i) => (i.aesthetic != null && i.aesthetic >= 0 ? i.aesthetic.toFixed(1) : "-");
const fmtLocal = (i) => (Number(i.local_score ?? i.tech_score ?? 0)).toFixed(2);

let curPath = "", parentPath = null, chosen = [], selBatch = null, which = "A";

// ---------- ① 資料夾瀏覽 ----------
async function loadDrives() {
  const d = await api("/api/drives");
  $("drives").innerHTML = d.map((x) => `<option>${x}</option>`).join("");
  const pref = d.find((x) => x.startsWith("U")) || d[0];
  $("drives").value = pref;
  browse(pref);
}
async function browse(p) {
  try {
    const r = await api("/api/browse?path=" + encodeURIComponent(p));
    curPath = r.path; parentPath = r.parent;
    $("cur").textContent = curPath;
    $("curcount").textContent = "";
    $("dirs").innerHTML = r.dirs.map((n) => `<div data-n="${esc(n)}">📁 ${esc(n)}</div>`).join("") || "<div>(沒有子資料夾)</div>";
    $("dirs").querySelectorAll("div[data-n]").forEach((el) => (el.onclick = () => browse(joinPath(curPath, el.dataset.n))));
  } catch (e) { $("cur").textContent = "無法開啟: " + e.message; }
}
const joinPath = (a, b) => (a.endsWith("\\") ? a + b : a + "\\" + b);
$("drives").onchange = () => browse($("drives").value);
$("up").onclick = () => parentPath && browse(parentPath);
$("addcur").onclick = async () => {
  if (!curPath || chosen.includes(curPath)) return;
  chosen.push(curPath); renderChosen();
  $("curcount").textContent = "統計照片數中...";
  try { const c = await api("/api/count?path=" + encodeURIComponent(curPath)); $("curcount").textContent = `此資料夾約 ${c.count}${c.count >= 50000 ? "+" : ""} 張`; } catch (e) {}
};
function renderChosen() {
  $("chosen").innerHTML = chosen.map((p, i) => `<span class="chip">${esc(p)} <b data-i="${i}">✕</b></span>`).join("");
  $("chosen").querySelectorAll("b").forEach((b) => (b.onclick = () => { chosen.splice(+b.dataset.i, 1); renderChosen(); }));
}

// ---------- ② 建立批次 ----------
async function loadModels() {
  const m = await api("/api/models");
  $("model").innerHTML = m.models.map((x) => `<option ${x === m.default ? "selected" : ""}>${esc(x)}</option>`).join("") || `<option>${esc(m.default)}</option>`;
  if (m.error) $("createmsg").textContent = "LM Studio 尚未連線: 請開啟 Local Server (之後 AI 階段會自動等待)";
}
$("create").onclick = async () => {
  try {
    const r = await post("/api/batches", {
      name: $("bname").value, folders: chosen, sample_n: +$("sample").value,
      b_ratio: +$("bratio").value / 100, a_ratio: +$("aratio").value / 100, model: $("model").value,
      keep_n: +$("keepn").value || 2, sim: +$("sim").value,
    });
    $("createmsg").textContent = `已建立批次 #${r.id}, 請在右側按「開始」`;
    selBatch = r.id; refreshBatches();
  } catch (e) { $("createmsg").textContent = e.message; }
};

// ---------- ③ 批次與進度 ----------
const STATUS = { new: "未開始", running: "執行中", paused: "已暫停", stopped: "已停止", done: "完成", error: "錯誤" };
let lastBatches = [];

async function refreshBatches() {
  lastBatches = await api("/api/batches");
  $("batches").innerHTML =
    "<tr><th>#</th><th>名稱</th><th>狀態</th><th>總數</th><th>候選</th><th>AI完成</th><th></th></tr>" +
    lastBatches.map((b) => {
      const p = b.progress;
      return `<tr style="${b.id === selBatch ? "background:#eef2ff" : ""}">
        <td>${b.id}</td><td>${esc(b.name)}</td><td>${STATUS[b.status] || b.status}</td>
        <td>${p.total}</td><td>${p.cand}</td><td>${p.vlm_done}/${p.cand}</td>
        <td><button data-s="${b.id}">開始/續跑</button> <button class="gray" data-v="${b.id}">看結果</button>
        <button class="red" data-d="${b.id}">刪除</button></td></tr>`;
    }).join("");
  $("batches").querySelectorAll("[data-s]").forEach((x) => (x.onclick = async () => {
    selBatch = +x.dataset.s;
    try { await post(`/api/batches/${selBatch}/start`); } catch (e) { alert(e.message); }
    pollStatus();
  }));
  $("batches").querySelectorAll("[data-v]").forEach((x) => (x.onclick = () => { selBatch = +x.dataset.v; showResults(); refreshBatches(); }));
  $("batches").querySelectorAll("[data-d]").forEach((x) => (x.onclick = async () => {
    if (!confirm("刪除此批次的進度與筆電上的縮圖快取? (不會動 NAS 與 output)")) return;
    try { await api(`/api/batches/${x.dataset.d}`, { method: "DELETE" }); } catch (e) { alert(e.message); }
    refreshBatches();
  }));
}

async function pollStatus() {
  try {
    const s = await api("/api/status");
    $("cpu").textContent = `CPU ${Math.round(s.cpu)}%`;
    let html = "";
    if (s.active) {
      const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
      html = `<div class="row"><b>批次 #${s.batch_id}</b> ${esc(s.stage)} ${s.paused ? "(已暫停)" : ""}
        <button class="gray" id="bpause">${s.paused ? "▶ 繼續" : "⏸ 暫停"}</button>
        <button class="red" id="bstop">■ 停止</button></div>
        <div class="bar"><i style="width:${pct}%"></i></div>
        <div class="path">${s.done} / ${s.total} (${pct}%) ${s.eta_sec != null ? "· 預估剩餘 " + fmtEta(s.eta_sec) : ""}</div>
        <div class="msg">${esc(s.message)}</div>`;
    } else if (s.message) {
      html = `<div class="msg">${esc(s.message)}</div>`;
    }
    $("live").innerHTML = html;
    if ($("bpause")) $("bpause").onclick = async () => { s.paused ? await post(`/api/batches/${s.batch_id}/start`) : await post("/api/pause"); pollStatus(); };
    if ($("bstop")) $("bstop").onclick = async () => { await post("/api/stop"); };
    const ex = s.export;
    if (ex && (ex.active || ex.message)) $("exportmsg").textContent = ex.active ? `匯出中 ${ex.done}/${ex.total}` : `${ex.message} → ${ex.folder}`;
    if (s.active || ex?.active) { refreshBatches(); }
  } catch (e) { /* 伺服器暫時無回應 */ }
}
setInterval(pollStatus, 2000);
setInterval(() => { if (!document.hidden) refreshBatches(); }, 6000);

// ---------- ④ 結果 ----------
async function showResults() {
  if (!selBatch) return;
  $("resultcard").style.display = "block";
  const b = lastBatches.find((x) => x.id === selBatch);
  if (b && document.activeElement !== $("ra") && document.activeElement !== $("rb")) {
    $("ra").value = Math.round(b.a_ratio * 100); $("rb").value = Math.round(b.b_ratio * 100);
    $("rkeep").value = b.keep_n ?? 2;
    const opts = [...$("rsim").options].map((o) => +o.value);
    const s = b.sim ?? 0.9;
    $("rsim").value = String(opts.reduce((p, c) => (Math.abs(c - s) < Math.abs(p - s) ? c : p)));
  }
  const r = await api(`/api/batches/${selBatch}/results?which=${which}`);
  $("rtitle").textContent = `批次 #${selBatch} · A=${r.a_total} 張 · B=${r.b_total} 張 (目前顯示 ${which})`;
  $("grid").innerHTML = r.items.map((i) => `
    <div class="ph ${i.manual === -1 ? "ex" : ""}">
      <img src="/api/thumb/${i.id}" loading="lazy" data-big="${i.id}">
      <div><b>${i.vlm_score != null ? i.vlm_score.toFixed(1) : "-"}</b> / 本機 ${fmtLocal(i)} / 美學 ${fmtAes(i)}<br>
      ${i.group_size > 1 ? `<span class="badge" data-grp="${i.id}">相似組 ${i.group_size} 張 ▸</span><br>` : ""}
      <span title="${esc(i.path)}">${esc(i.reason)}</span><br>
      <a href="#" data-m="1" data-id="${i.id}">★必選</a> <a href="#" data-m="-1" data-id="${i.id}">✕排除</a>
      <a href="#" data-m="0" data-id="${i.id}">還原</a></div></div>`).join("");
  $("grid").querySelectorAll("img[data-big]").forEach((im) => (im.onclick = () => { $("bigimg").src = im.src; $("big").style.display = "flex"; }));
  $("grid").querySelectorAll("[data-grp]").forEach((el) => (el.onclick = () => showGroup(+el.dataset.grp)));
  $("grid").querySelectorAll("a[data-m]").forEach((a) => (a.onclick = async (ev) => {
    ev.preventDefault();
    await post(`/api/photos/${a.dataset.id}/manual`, { value: +a.dataset.m });
    showResults();
  }));
}
async function showGroup(pid) {
  const r = await api(`/api/photos/${pid}/group`);
  $("grpgrid").innerHTML = r.items.map((i) => `
    <div class="ph ${i.dup_of == null ? "keep" : "drop"}">
      <img src="/api/thumb/${i.id}" loading="lazy" data-big="${i.id}">
      <div>${i.dup_of == null ? "保留" : "剔除"} · 本機 ${fmtLocal(i)} · 美學 ${fmtAes(i)}<br>
      <a href="#" data-gm="1" data-id="${i.id}">★必選</a> <a href="#" data-gm="-1" data-id="${i.id}">✕排除</a> <a href="#" data-gm="0" data-id="${i.id}">還原</a></div></div>`).join("");
  $("grpgrid").querySelectorAll("img[data-big]").forEach((im) => (im.onclick = () => { $("bigimg").src = im.src; $("big").style.display = "flex"; }));
  $("grpgrid").querySelectorAll("a[data-gm]").forEach((a) => (a.onclick = async (ev) => {
    ev.preventDefault();
    await post(`/api/photos/${a.dataset.id}/manual`, { value: +a.dataset.gm });
    showGroup(pid); showResults();
  }));
  $("grp").style.display = "block";
}
$("regroup").onclick = async () => {
  try {
    const r = await post(`/api/batches/${selBatch}/regroup`, { keep_n: +$("rkeep").value || 1, sim: +$("rsim").value });
    $("exportmsg").textContent = `重新分組: ${r.groups} 組, 剔除 ${r.dropped} 張, 候選 ${r.cand} 張。若有新候選尚未 AI 評分, 請按「開始/續跑」補評。`;
    await refreshBatches(); showResults();
  } catch (e) { alert(e.message); }
};
$("tabA").onclick = () => { which = "A"; showResults(); };
$("tabB").onclick = () => { which = "B"; showResults(); };
$("saveRatio").onclick = async () => {
  await post(`/api/batches/${selBatch}/ratios`, { a_ratio: +$("ra").value / 100, b_ratio: +$("rb").value / 100 });
  await refreshBatches(); showResults();
};
$("export").onclick = async () => {
  try { await post(`/api/batches/${selBatch}/export`); pollStatus(); } catch (e) { alert(e.message); }
};
$("openout").onclick = () => post("/api/open-output");

// ---------- 檔案指紋快取 ----------
const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString() : "-");
async function refreshCache() {
  try {
    const s = await api("/api/cache/stats");
    $("cachestats").innerHTML =
      `已索引 ${s.files} 個檔案 (尚未算指紋 ${s.files_no_fp}, 暫時找不到 ${s.files_missing})<br>` +
      `快取分析 ${s.cached} · 美學 ${s.aesthetic} · AI ${s.vlm} · 縮圖 ${s.thumbs} 張 ${s.thumb_gb}/${s.thumb_limit_gb} GB · 資料庫 ${s.db_mb} MB` +
      (s.roots.length ? "<br>" + s.roots.map((r) => `${esc(r.path)} (${r.last_count} 個, ${fmtTime(r.last_scan)})`).join("<br>") : "");
    $("bkdir").textContent = s.backup_dir || "(未設定)";
  } catch (e) { /* 忽略 */ }
}
const runJob = async (url, body) => {
  try { await post(url, body); $("cachemsg").textContent = "已開始..."; pollStatus(); }
  catch (e) { $("cachemsg").textContent = e.message; }
};
$("idxcur").onclick = () => curPath && runJob("/api/index/start", { roots: [curPath], force: $("idxforce").checked });
$("idxchosen").onclick = () => (chosen.length ? runJob("/api/index/start", { roots: chosen, force: $("idxforce").checked }) : ($("cachemsg").textContent = "請先在上方「加入目前資料夾」選好資料夾"));
$("importold").onclick = () => runJob("/api/cache/import-old");
$("trim").onclick = async () => { const r = await post("/api/cache/trim"); $("cachemsg").textContent = `已清掉 ${r.removed} 張縮圖`; refreshCache(); };
$("purge").onclick = async () => { const r = await post("/api/cache/purge-missing"); $("cachemsg").textContent = `已清除 ${r.purged} 個久未出現的檔案`; refreshCache(); };
$("setbk").onclick = async () => { if (!curPath) return; await post("/api/settings", { key: "backup_dir", value: curPath }); refreshCache(); };
$("dobk").onclick = async () => {
  const d = $("bkdir").textContent;
  if (!d || d.startsWith("(")) { $("cachemsg").textContent = "請先瀏覽到備份資料夾, 再按「用目前瀏覽的資料夾當備份位置」"; return; }
  runJob("/api/cache/backup", { folder: d, thumbs: $("bkthumbs").checked });
};
$("dorestore").onclick = async () => {
  const d = $("bkdir").textContent;
  if (!d || d.startsWith("(")) { $("cachemsg").textContent = "尚未設定備份資料夾"; return; }
  if (confirm("從備份資料夾合併快取到目前資料庫? (只補進本機沒有的, 不覆蓋你現有的批次)")) runJob("/api/cache/restore", { folder: d, thumbs: $("bkthumbs").checked });
};
let wasJob = false;
setInterval(async () => {
  try {
    const j = (await api("/api/status")).job;
    if (j) {
      const pct = j.total ? Math.round((j.done / j.total) * 100) : 0;
      if (j.active) $("cachemsg").innerHTML = `<b>${esc(j.name)}</b> ${j.total ? `${j.done}/${j.total} (${pct}%)` : ""} ${j.eta_sec != null ? "· 剩餘 " + fmtEta(j.eta_sec) : ""} ${esc(j.message)} <button class="red" onclick="post('/api/job/stop')">停止</button>`;
      else if (j.message) $("cachemsg").textContent = j.message;
      if (wasJob && !j.active) refreshCache();
      wasJob = j.active;
    }
  } catch (e) { /* 忽略 */ }
}, 2000);
setInterval(() => { if (!document.hidden) refreshCache(); }, 30000);

loadDrives(); loadModels(); refreshBatches(); pollStatus(); refreshCache();
