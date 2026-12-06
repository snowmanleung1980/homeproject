import "./styles.css";
import { connectAm520 } from "./am520/stub";
import {
  connect7545,
  exportAllCsv,
  occupiedLogs,
  runCatalog,
  runDownloadSelected,
  type CsvFile,
  type DeviceIdentity,
  type LogHeader,
  type Tsi7545Session,
} from "./tsi7545";

type Instrument = "am520" | "tsi7545";

const app = document.querySelector<HTMLDivElement>("#app");
if (!app) throw new Error("#app missing");

let instrument: Instrument = "tsi7545";
let session: Tsi7545Session | null = null;
let identity: DeviceIdentity | null = null;
let catalog: LogHeader[] = [];
let selected = new Set<number>();
let csvFiles: CsvFile[] = [];
let abort: AbortController | null = null;

function render(): void {
  const occupied = occupiedLogs(catalog);
  const transportKind = session?.transport.kind;

  app!.innerHTML = `
    <header>
      <h1 class="brand">IAQ Downloader</h1>
      <p class="tagline">手機 OTG 下載頭 — 選儀器、連線、依 log_index 匯出 CSV。</p>
    </header>

    <section class="panel" aria-label="選擇儀器">
      <h2>儀器</h2>
      <div class="instrument-grid" role="group">
        <button type="button" class="instrument" data-inst="am520" aria-pressed="${instrument === "am520"}">
          <strong>AM520</strong>
          <span>FTDI 0403:6001 · ASCII／WebUSB（平行分支合併中）</span>
        </button>
        <button type="button" class="instrument" data-inst="tsi7545" aria-pressed="${instrument === "tsi7545"}">
          <strong>TSI 7545</strong>
          <span>Vendor Bulk 0894:0008 · SEL／PREP／RD</span>
        </button>
      </div>
    </section>

    <section class="panel">
      <h2>連接</h2>
      <div class="actions">
        <button type="button" class="primary" id="btn-connect">連接 ${instrument === "tsi7545" ? "7545" : "AM520"}</button>
        <button type="button" class="ghost" id="btn-disconnect" ${session ? "" : "disabled"}>斷開</button>
      </div>
      <div class="meta" id="meta">
        ${
          identity
            ? `<div>型號 <b>${esc(identity.model)}</b> · 序號 <b>${esc(identity.serial)}</b></div>
               <div>韌體 <b>${esc(identity.firmware || "—")}</b> · 傳輸 <b>${esc(transportKind || "")}</b></div>`
            : `<div>尚未連線。需 OTG 資料線 + Chrome Android（HTTPS）。</div>`
        }
      </div>
      <p class="hint">7545 先試純 WebUSB；失敗時看狀態列是否提示原生 USB Host stub。</p>
    </section>

    <section class="panel">
      <h2>目錄</h2>
      <div class="actions">
        <button type="button" class="primary" id="btn-catalog" ${session && instrument === "tsi7545" ? "" : "disabled"}>掃描 0–99</button>
        <button type="button" class="ghost" id="btn-select-occ" ${occupied.length ? "" : "disabled"}>全選有資料</button>
      </div>
      <div class="progress" aria-hidden="true"><i id="prog"></i></div>
      <table class="log-table">
        <thead>
          <tr><th></th><th>idx</th><th>名稱</th><th>狀態</th><th>size*</th></tr>
        </thead>
        <tbody id="log-body">
          ${
            catalog.length === 0
              ? `<tr class="empty"><td colspan="5">尚未掃描</td></tr>`
              : occupied.length === 0
                ? `<tr class="empty"><td colspan="5">掃描完成：無佔用槽</td></tr>`
                : occupied.map((h) => rowHtml(h)).join("")
          }
        </tbody>
      </table>
      <p class="hint">* size-like 欄位（header+16）≠ 筆數；下載以實際 0x2020 次數為準。空槽 occupancy=0xffffffff。</p>
    </section>

    <section class="panel">
      <h2>下載 / CSV</h2>
      <div class="actions">
        <button type="button" class="primary" id="btn-download" ${session && selected.size ? "" : "disabled"}>下載勾選</button>
        <button type="button" class="ghost" id="btn-cancel" ${abort ? "" : "disabled"}>取消</button>
        <button type="button" class="ghost" id="btn-export" ${csvFiles.length ? "" : "disabled"}>分享／存檔 (${csvFiles.length})</button>
      </div>
      <p id="status" class="status" role="status"></p>
    </section>
  `;

  wire();
}

function rowHtml(h: LogHeader): string {
  return `<tr class="${h.occupied ? "" : "empty"}">
    <td><input type="checkbox" data-log="${h.logIndex}" ${selected.has(h.logIndex) ? "checked" : ""} ${h.occupied ? "" : "disabled"} /></td>
    <td>${h.logIndex}</td>
    <td>${esc(h.name)}</td>
    <td>${h.occupied ? "有資料" : "空"}</td>
    <td>${h.occupied ? h.sizeLike : "—"}</td>
  </tr>`;
}

function wire(): void {
  app!.querySelectorAll<HTMLButtonElement>(".instrument").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.inst as Instrument;
      if (next === instrument) return;
      void disconnect();
      instrument = next;
      catalog = [];
      selected.clear();
      csvFiles = [];
      render();
    });
  });

  app!.querySelector("#btn-connect")?.addEventListener("click", () => void onConnect());
  app!.querySelector("#btn-disconnect")?.addEventListener("click", () => void disconnect());
  app!.querySelector("#btn-catalog")?.addEventListener("click", () => void onCatalog());
  app!.querySelector("#btn-select-occ")?.addEventListener("click", () => {
    selected = new Set(occupiedLogs(catalog).map((h) => h.logIndex));
    render();
  });
  app!.querySelector("#btn-download")?.addEventListener("click", () => void onDownload());
  app!.querySelector("#btn-cancel")?.addEventListener("click", () => {
    abort?.abort();
    setStatus("已要求取消…");
  });
  app!.querySelector("#btn-export")?.addEventListener("click", () => void onExport());

  app!.querySelectorAll<HTMLInputElement>("input[data-log]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const idx = Number(cb.dataset.log);
      if (cb.checked) selected.add(idx);
      else selected.delete(idx);
      const dl = app!.querySelector<HTMLButtonElement>("#btn-download");
      if (dl) dl.disabled = !(session && selected.size);
    });
  });
}

async function onConnect(): Promise<void> {
  setStatus("請求 USB 權限…");
  try {
    if (instrument === "am520") {
      connectAm520();
      return;
    }
    session = await connect7545();
    identity = session.identity;
    setStatus(`已連線（${session.transport.kind}）：${identity.model} / ${identity.serial}`, "ok");
    render();
  } catch (err) {
    setStatus(String(err), "err");
  }
}

async function disconnect(): Promise<void> {
  abort?.abort();
  abort = null;
  if (session) {
    try {
      await session.close();
    } catch {
      /* ignore */
    }
  }
  session = null;
  identity = null;
  catalog = [];
  selected.clear();
  render();
}

async function onCatalog(): Promise<void> {
  if (!session) return;
  abort = new AbortController();
  setStatus("掃描目錄 0–99…");
  setProgress(0);
  try {
    catalog = await runCatalog(session, {
      signal: abort.signal,
      onProgress: (p) => {
        setProgress(((p.logIndex + 1) / 100) * 100);
        setStatus(p.message || `掃描 ${p.logIndex}`);
      },
    });
    selected = new Set(occupiedLogs(catalog).map((h) => h.logIndex));
    setStatus(
      `目錄完成：${occupiedLogs(catalog).length} 筆有資料 / ${catalog.length} slots`,
      "ok",
    );
    render();
  } catch (err) {
    setStatus(String(err), "err");
  } finally {
    abort = null;
    setProgress(0);
  }
}

async function onDownload(): Promise<void> {
  if (!session) return;
  abort = new AbortController();
  setStatus("下載中…");
  try {
    // Screen Wake Lock during batch download
    let wake: WakeLockSentinel | null = null;
    try {
      wake = (await navigator.wakeLock?.request("screen")) ?? null;
    } catch {
      /* optional */
    }

    const { downloads, csvFiles: files } = await runDownloadSelected(
      session,
      catalog,
      [...selected],
      {
        signal: abort.signal,
        onProgress: (p) => {
          setStatus(p.message || "");
          if (p.phase === "download") {
            setProgress(Math.min(95, 10 + p.recordCountSoFar / 10));
          }
        },
      },
    );

    csvFiles = files;
    const summary = downloads
      .map((d) => `${d.header.name}:${d.records.length}${d.partial ? "*" : ""}`)
      .join(", ");
    setStatus(`下載完成 — ${summary}（* = partial）。請對照 TrakPro 筆數。`, "ok");
    setProgress(100);
    render();
    await wake?.release();
  } catch (err) {
    setStatus(String(err), "err");
  } finally {
    abort = null;
  }
}

async function onExport(): Promise<void> {
  try {
    await exportAllCsv(csvFiles);
    setStatus(`已觸發分享／下載 ${csvFiles.length} 個 CSV`, "ok");
  } catch (err) {
    setStatus(String(err), "err");
  }
}

function setStatus(msg: string, kind?: "ok" | "err"): void {
  const el = app!.querySelector("#status");
  if (!el) return;
  el.textContent = msg;
  el.className = `status${kind ? ` ${kind}` : ""}`;
}

function setProgress(pct: number): void {
  const el = app!.querySelector<HTMLElement>("#prog");
  if (el) el.style.width = `${Math.max(0, Math.min(100, pct))}%`;
}

function esc(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

interface WakeLockSentinel {
  release(): Promise<void>;
}

render();
