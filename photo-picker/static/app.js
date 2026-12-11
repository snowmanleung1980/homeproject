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
        <button class="gray" data-f="${b.id}">找重複</button>
        <button class="red" data-d="${b.id}">刪除</button></td></tr>`;
    }).join("");
  $("batches").querySelectorAll("[data-s]").forEach((x) => (x.onclick = async () => {
    selBatch = +x.dataset.s;
    try { await post(`/api/batches/${selBatch}/start`); } catch (e) { alert(e.message); }
    pollStatus();
  }));
  $("batches").querySelectorAll("[data-v]").forEach((x) => (x.onclick = () => { selBatch = +x.dataset.v; showResults(); refreshBatches(); }));
  $("batches").querySelectorAll("[data-f]").forEach((x) => (x.onclick = () => { selBatch = +x.dataset.f; openFindDup(); }));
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

// ---------- 找重複 (Phase A/B/C) ----------
const fmtBytes = (n) => {
  n = Number(n) || 0;
  if (n >= 1e9) return (n / 1e9).toFixed(1) + " GB";
  if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + " KB";
  return n + " B";
};
let dupVersion = 0;
let dupTab = "groups";

function setDupTab(tab) {
  dupTab = tab;
  $("dupgroupsview").style.display = tab === "groups" ? "block" : "none";
  $("dupauditview").style.display = tab === "audit" ? "block" : "none";
  $("duptabgroups").className = tab === "groups" ? "active" : "gray";
  $("duptabaudit").className = tab === "audit" ? "active" : "gray";
}

async function openFindDup() {
  if (!selBatch) { alert("請先選一個批次"); return; }
  $("duppanel").style.display = "block";
  setDupTab("groups");
  await loadFindDup();
}
async function loadFindDup() {
  if (!selBatch) return;
  $("dupmsg").textContent = "載入中…";
  try {
    const kind = $("dupkind").value;
    const media = $("dupmedia").value;
    const showQ = $("dupshowq").checked;
    const q = showQ ? "&include_quarantined=true" : "";
    const r = await api(`/api/batches/${selBatch}/duplicates?kind=${kind}&media=${media}&min_size=2${q}`);
    dupVersion = r.dup_selection_version || 0;
    $("duptitle").textContent = `批次 #${selBatch} · ${r.count} 組 · v${dupVersion}`;
    if (!r.groups.length) {
      $("duplist").innerHTML = "<div class='msg'>沒有符合條件的重複組（需已跑過 L0／分組）。</div>";
      $("dupmsg").textContent = "";
      return;
    }
    $("duplist").innerHTML = r.groups.map((g) => {
      const risk = (g.kind === "exact" || (g.kinds || []).includes("exact") && !(g.kinds || []).includes("near"))
        ? `<span class="badge exact">完全相同</span>`
        : g.kind === "mixed"
          ? `<span class="badge exact">完全相同</span> <span class="badge near">近似</span>`
          : `<span class="badge near">近似</span>`;
      const live = g.has_live_pair ? `<span class="badge live">Live 配對提示</span>` : "";
      const members = (g.members || []).map((m) => {
        const isQ = !!m.quarantined_at;
        const cls = isQ ? "dup-q" : (m.dup_action === "delete" ? "dup-del" : m.dup_action === "keep" || m.suggested_keep ? "dup-keep" : "");
        const checked = m.dup_action === "delete" ? "checked" : "";
        const liveM = m.has_live_pair ? `<span class="badge live">Live</span> ` : "";
        const res = (m.width && m.height) ? `${m.width}×${m.height}` : "";
        const undoBtn = isQ
          ? `<button class="gray" data-undophoto="${m.id}">Undo 還原</button>`
          : `<label><input type="checkbox" data-del="${m.id}" ${checked}> 待刪</label>`;
        return `<div class="ph ${cls}" data-mid="${m.id}">
          <img src="/api/thumb/${m.id}" loading="lazy" data-big="${m.id}" onerror="this.style.opacity=.2">
          <div class="dup-actions">
            ${undoBtn}
            ${isQ ? '<span class="badge near">已隔離</span> ' : ""}
            ${m.suggested_keep ? "<b>建議保留</b> " : ""}
            <span class="badge media">${esc(m.badge || "")}</span>
            ${m.member_kind === "exact" ? '<span class="badge exact">完全相同</span>' : m.member_kind === "near" ? '<span class="badge near">近似</span>' : ""}
            ${liveM}<br>
            本機 ${fmtLocal(m)} · AI ${m.vlm_score != null ? m.vlm_score.toFixed(1) : "-"}
            ${res ? " · " + res : ""} · ${fmtBytes(m.size)}<br>
            <span class="path" title="${esc(m.path)}">${esc((m.path || "").split(/[/\\\\]/).pop())}</span>
            ${m.fp_short ? `<br><code>${esc(m.fp_short)}</code>` : ""}
          </div></div>`;
      }).join("");
      return `<div class="dup-group" data-grp="${g.grp}">
        <h3>${risk} <span class="badge media">${esc(g.media)}</span> ${live}
          <span>${g.size} 檔 · ${fmtBytes(g.total_bytes)}</span>
          <span class="path">grp=${g.grp}</span></h3>
        <div class="grid">${members}</div>
      </div>`;
    }).join("");
    $("duplist").querySelectorAll("img[data-big]").forEach((im) => {
      im.onclick = () => { $("bigimg").src = im.src; $("big").style.display = "flex"; };
    });
    $("duplist").querySelectorAll("input[data-del]").forEach((cb) => {
      cb.onchange = () => toggleDupDelete(+cb.dataset.del, cb.checked, cb);
    });
    $("duplist").querySelectorAll("button[data-undophoto]").forEach((btn) => {
      btn.onclick = () => undoByPhoto(+btn.dataset.undophoto, btn);
    });
    $("dupmsg").textContent = r.truncated ? "列表已截斷，請縮小篩選。" : "";
  } catch (e) {
    $("dupmsg").textContent = e.message;
  }
}
async function toggleDupDelete(id, wantDelete, cb) {
  try {
    const action = wantDelete ? "delete" : "keep";
    const r = await post(`/api/batches/${selBatch}/duplicates/selection`, {
      items: [{ id, action }],
    });
    dupVersion = r.dup_selection_version;
    await loadFindDup();
  } catch (e) {
    if (cb) cb.checked = !wantDelete;
    alert(e.message);
  }
}

function fmtUndoResult(r) {
  const ok = r.success_count ?? (r.restored || []).length;
  const fail = r.fail_count ?? (r.errors || []).length;
  const conflicts = (r.restored || []).filter((x) => x && x.conflict).length;
  let msg = `還原成功 ${ok}／失敗 ${fail}`;
  if (conflicts) msg += `（路徑衝突改名 ${conflicts}）`;
  if ((r.errors || []).length) {
    msg += "\n" + r.errors.slice(0, 5).map((e) => `#${e.id}: ${e.error}`).join("\n");
  }
  return msg;
}

async function runUndo(auditIds) {
  if (!auditIds || !auditIds.length) {
    alert("沒有可還原的審計列");
    return null;
  }
  const r = await post("/api/delete/undo", { audit_ids: auditIds });
  return r;
}

async function undoByPhoto(photoId, btn) {
  try {
    if (btn) btn.disabled = true;
    const st = encodeURIComponent("quarantined,partial_failed");
    const r = await api(`/api/delete/audit?batch_id=${selBatch}&action_status=${st}&limit=200`);
    const ids = (r.items || []).filter((x) => x.photo_id === photoId).map((x) => x.id);
    const out = await runUndo(ids);
    if (out) {
      $("dupmsg").textContent = fmtUndoResult(out);
      await loadFindDup();
    }
  } catch (e) {
    alert(e.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function loadDupAudit() {
  if (!selBatch) return;
  $("dupauditmsg").textContent = "載入中…";
  try {
    const st = $("dupauditstatus").value;
    const q = st ? `&action_status=${encodeURIComponent(st)}` : "";
    const r = await api(`/api/delete/audit?batch_id=${selBatch}&limit=200${q}`);
    $("duptitle").textContent = `批次 #${selBatch} · 最近刪除 ${r.count || 0}`;
    if (!(r.items || []).length) {
      $("dupauditlist").innerHTML = "<div class='msg'>尚無刪除／隔離紀錄。</div>";
      $("dupauditmsg").textContent = "";
      return;
    }
    $("dupauditlist").innerHTML = r.items.map((it) => {
      const canUndo = it.action_status === "quarantined" || it.action_status === "partial_failed";
      const chk = canUndo
        ? `<input type="checkbox" data-audit="${it.id}" ${it.action_status === "quarantined" ? "checked" : ""}>`
        : "";
      const undoOne = canUndo
        ? `<button class="gray" data-undoone="${it.id}">Undo</button>`
        : "";
      return `<div class="dup-audit-row">
        ${chk}
        <div style="min-width:88px"><b>${esc(it.action_status)}</b><br>#${it.id}</div>
        <div class="path" title="${esc(it.src_path)}">${esc(it.src_path)}
          ${it.quarantine_path ? `<br>→ ${esc(it.quarantine_path)}` : ""}
          ${it.error_msg ? `<br><span style="color:#b45309">${esc(it.error_msg)}</span>` : ""}
        </div>
        <div style="min-width:120px">${fmtBytes(it.file_size)}<br>${esc(it.created_at || "")}
          ${it.restored_at ? `<br>還原 ${esc(it.restored_at)}` : ""}</div>
        ${undoOne}
      </div>`;
    }).join("");
    $("dupauditlist").querySelectorAll("button[data-undoone]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          btn.disabled = true;
          const out = await runUndo([+btn.dataset.undoone]);
          $("dupauditmsg").textContent = fmtUndoResult(out);
          await loadDupAudit();
        } catch (e) {
          alert(e.message);
          btn.disabled = false;
        }
      };
    });
    $("dupauditmsg").textContent = "";
  } catch (e) {
    $("dupauditmsg").textContent = e.message;
  }
}

$("finddup").onclick = () => openFindDup();
$("dupreload").onclick = () => loadFindDup();
$("dupkind").onchange = () => loadFindDup();
$("dupmedia").onchange = () => loadFindDup();
$("dupshowq").onchange = () => loadFindDup();
$("duptabgroups").onclick = () => { setDupTab("groups"); loadFindDup(); };
$("duptabaudit").onclick = () => { setDupTab("audit"); loadDupAudit(); };
$("dupauditreload").onclick = () => loadDupAudit();
$("dupauditstatus").onchange = () => loadDupAudit();
$("dupundoselected").onclick = async () => {
  try {
    const ids = [...$("dupauditlist").querySelectorAll("input[data-audit]:checked")].map((x) => +x.dataset.audit);
    if (!ids.length) { alert("請勾選要還原的列"); return; }
    $("dupauditmsg").textContent = "還原中…";
    const out = await runUndo(ids);
    $("dupauditmsg").textContent = fmtUndoResult(out);
    await loadDupAudit();
    if ($("dupshowq").checked) await loadFindDup();
  } catch (e) {
    $("dupauditmsg").textContent = e.message;
    alert(e.message);
  }
};
$("dupapplyl0").onclick = async () => {
  try {
    const r = await post(`/api/batches/${selBatch}/duplicates/selection/apply-l0-defaults`);
    $("dupmsg").textContent = `已套用 L0 預設：${r.groups_updated || 0} 組、${r.rows_updated || 0} 列 · v${r.dup_selection_version}`;
    await loadFindDup();
  } catch (e) { alert(e.message); }
};
$("dupclear").onclick = async () => {
  try {
    const r = await post(`/api/batches/${selBatch}/duplicates/selection/clear`, { clear_all: false });
    $("dupmsg").textContent = `已清除待刪標記 ${r.cleared || 0} · v${r.dup_selection_version}`;
    await loadFindDup();
  } catch (e) { alert(e.message); }
};

let dupDry = null;
$("dupdryrun").onclick = async () => {
  if (!selBatch) return;
  $("dupdelmsg").textContent = "預覽計算中…";
  $("dupdelmodal").style.display = "block";
  $("dupdelconfirm").checked = false;
  $("dupdelcommit").disabled = true;
  try {
    const r = await post(`/api/batches/${selBatch}/duplicates/delete/dry-run`, {});
    dupDry = r;
    dupVersion = r.dup_selection_version || dupVersion;
    const probe = r.write_probe || {};
    const free = r.free_space || {};
    $("dupdelsummary").innerHTML =
      `模式 <b>${esc(r.mode)}</b> · 選取 v${r.dup_selection_version}<br>` +
      `將處理 <b>${r.file_count}</b> 個檔（含 sidecar／XMP）· ${fmtBytes(r.total_bytes)}<br>` +
      `隔離目錄：<span class="path">${esc(r.quarantine_dir)}</span><br>` +
      `寫入探測：${probe.skipped ? "略過" : (probe.ok ? "通過" : "失敗 — " + esc(probe.error || ""))}<br>` +
      `跨卷空間：${free.skipped ? "略過（同卷）" : (free.ok ? "充足" : "不足")}` +
      (r.aborted_groups ? `<br>已中止 ${r.aborted_groups} 組（全檔 hash 不符等）` : "");
    const warns = (r.warnings || []).map((w) => esc(w.message || w.code)).join("<br>");
    $("dupdelwarn").innerHTML = warns || "";
    $("dupdelpaths").innerHTML = (r.paths || []).slice(0, 200).map((p) =>
      `<div>${esc(p.role)} · ${fmtBytes(p.file_size)} · <span class="path">${esc(p.src_path)}</span></div>`
    ).join("") || "(無路徑)";
    $("dupdelmsg").textContent = r.can_commit ? "請勾選確認後執行。" : "目前無法執行（見警告／探測結果）。";
    $("dupdelconfirm").onchange = () => {
      $("dupdelcommit").disabled = !($("dupdelconfirm").checked && r.can_commit && r.confirm_token);
    };
  } catch (e) {
    dupDry = null;
    $("dupdelsummary").textContent = "";
    $("dupdelwarn").textContent = "";
    $("dupdelpaths").textContent = "";
    $("dupdelmsg").textContent = e.message;
  }
};
$("dupdelcommit").onclick = async () => {
  if (!dupDry || !dupDry.confirm_token || !$("dupdelconfirm").checked) return;
  $("dupdelcommit").disabled = true;
  $("dupdelmsg").textContent = "提交中…";
  try {
    await post(`/api/batches/${selBatch}/duplicates/delete/commit`, {
      confirm_token: dupDry.confirm_token,
      mode: dupDry.mode,
      quarantine_dir: dupDry.quarantine_dir,
    });
    $("dupdelmsg").textContent = "已開始隔離工作，可在快取區查看進度。";
    pollStatus();
    setTimeout(() => loadFindDup(), 1500);
  } catch (e) {
    $("dupdelmsg").textContent = e.message;
    $("dupdelcommit").disabled = false;
  }
};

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
