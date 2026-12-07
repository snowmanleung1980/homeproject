import "./styles.css";
import {
  FtdiTransport,
  identifyDevice as identifyAm520,
  catalogLogs,
  downloadLog,
  withWakeLock,
  buildCsvBlob,
  type DeviceIdentity as Am520Identity,
  type LogInfo,
} from "./am520";
import {
  connect7545,
  exportAllCsv,
  occupiedLogs,
  runCatalog,
  runDownloadSelected,
  TSI7545_BUILD_ID,
  type CsvFile,
  type DeviceIdentity as TsiIdentity,
  type LogHeader,
  type Tsi7545Session,
} from "./tsi7545";

type Instrument = "am520" | "tsi7545";

interface Am520Session {
  transport: FtdiTransport;
  identity: Am520Identity;
}

interface DisplayLog {
  logIndex: number;
  name: string;
  occupied: boolean;
  detail: string;
}

interface ReadyCsv {
  filename: string;
  text: string;
  logIndex: number;
}

const app = document.querySelector<HTMLDivElement>("#app");
if (!app) throw new Error("#app missing");

let instrument: Instrument = "tsi7545";
let am520: Am520Session | null = null;
let session7545: Tsi7545Session | null = null;
let identityLabel: { model: string; serial: string; firmware?: string; transport?: string } | null =
  null;
let displayLogs: DisplayLog[] = [];
let am520Catalog: LogInfo[] = [];
let catalog7545: LogHeader[] = [];
let selected = new Set<number>();
let csvFiles: ReadyCsv[] = [];
let abort: AbortController | null = null;

function connected(): boolean {
  return instrument === "am520" ? !!am520 : !!session7545;
}

function render(): void {
  const occupied = displayLogs.filter((h) => h.occupied);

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
          <span>FTDI 0403:6001 · ASCII／WebUSB</span>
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
        <button type="button" class="ghost" id="btn-disconnect" ${connected() ? "" : "disabled"}>斷開</button>
      </div>
      <div class="meta" id="meta">
        ${
          identityLabel
            ? `<div>型號 <b>${esc(identityLabel.model)}</b> · 序號 <b>${esc(identityLabel.serial)}</b></div>
               <div>韌體 <b>${esc(identityLabel.firmware || "—")}</b> · 傳輸 <b>${esc(identityLabel.transport || "")}</b></div>`
            : `<div>尚未連線。需 OTG 資料線 + Chrome Android（HTTPS）。</div>`
        }
      </div>
      <p class="hint">${instrument === "am520" ? "AM520：枚舉 FTDI 0403:6001，115200 8N1。" : `7545 先試純 WebUSB；失敗時看狀態列 debug。build <code>${TSI7545_BUILD_ID}</code>`}</p>
    </section>

    <section class="panel">
      <h2>目錄</h2>
      <div class="actions">
        <button type="button" class="primary" id="btn-catalog" ${connected() ? "" : "disabled"}>掃描目錄</button>
        <button type="button" class="ghost" id="btn-select-occ" ${occupied.length ? "" : "disabled"}>全選有資料</button>
      </div>
      <div class="progress" aria-hidden="true"><i id="prog"></i></div>
      <table class="log-table">
        <thead>
          <tr><th></th><th>idx</th><th>名稱</th><th>狀態</th><th>詳情</th></tr>
        </thead>
        <tbody id="log-body">
          ${
            displayLogs.length === 0
              ? `<tr class="empty"><td colspan="5">尚未掃描</td></tr>`
              : occupied.length === 0
                ? `<tr class="empty"><td colspan="5">掃描完成：無佔用槽</td></tr>`
                : occupied.map((h) => rowHtml(h)).join("")
          }
        </tbody>
      </table>
    </section>

    <section class="panel">
      <h2>下載 / CSV</h2>
      <div class="actions">
        <button type="button" class="primary" id="btn-download" ${connected() && selected.size ? "" : "disabled"}>下載勾選</button>
        <button type="button" class="ghost" id="btn-cancel" ${abort ? "" : "disabled"}>取消</button>
        <button type="button" class="ghost" id="btn-export" ${csvFiles.length ? "" : "disabled"}>分享／存檔 (${csvFiles.length})</button>
      </div>
      <p id="status" class="status" role="status"></p>
    </section>
  `;

  wire();
}

function rowHtml(h: DisplayLog): string {
  return `<tr class="${h.occupied ? "" : "empty"}">
    <td><input type="checkbox" data-log="${h.logIndex}" ${selected.has(h.logIndex) ? "checked" : ""} ${h.occupied ? "" : "disabled"} /></td>
    <td>${h.logIndex}</td>
    <td>${esc(h.name)}</td>
    <td>${h.occupied ? "有資料" : "空"}</td>
    <td>${esc(h.detail)}</td>
  </tr>`;
}

function wire(): void {
  app!.querySelectorAll<HTMLButtonElement>(".instrument").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.inst as Instrument;
      if (next === instrument) return;
      void disconnect();
      instrument = next;
      displayLogs = [];
      am520Catalog = [];
      catalog7545 = [];
      selected.clear();
      csvFiles = [];
      render();
    });
  });

  app!.querySelector("#btn-connect")?.addEventListener("click", () => void onConnect());
  app!.querySelector("#btn-disconnect")?.addEventListener("click", () => void disconnect());
  app!.querySelector("#btn-catalog")?.addEventListener("click", () => void onCatalog());
  app!.querySelector("#btn-select-occ")?.addEventListener("click", () => {
    selected = new Set(displayLogs.filter((h) => h.occupied).map((h) => h.logIndex));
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
      if (dl) dl.disabled = !(connected() && selected.size);
    });
  });
}

async function onConnect(): Promise<void> {
  setStatus("請求 USB 權限…");
  try {
    if (instrument === "am520") {
      const transport = await FtdiTransport.connect();
      const identity = await identifyAm520(transport);
      am520 = { transport, identity };
      identityLabel = {
        model: identity.model,
        serial: identity.serial,
        firmware: identity.identify,
        transport: "webusb-ftdi",
      };
      setStatus(`已連線 AM520：${identity.model} / ${identity.serial}`, "ok");
      render();
      return;
    }

    const debugLines: string[] = [];
    const onDebug = (line: string) => {
      debugLines.push(line);
      // Keep last few lines visible during connect (field diagnosis).
      const tail = debugLines.slice(-6).join(" | ");
      setStatus(tail);
    };
    setStatus(`7545 connect ${TSI7545_BUILD_ID}…`);
    session7545 = await connect7545({ onDebug });
    const id = session7545.identity as TsiIdentity;
    identityLabel = {
      model: id.model,
      serial: id.serial,
      firmware: id.firmware,
      transport: session7545.transport.kind,
    };
    setStatus(
      `已連線（${session7545.transport.kind}/${TSI7545_BUILD_ID}${session7545.strategy ? "/" + session7545.strategy : ""}）：${id.model} / ${id.serial}`,
      "ok",
    );
    render();
  } catch (err) {
    // On failure keep the debug tail so phone shows EP/OUT/IN progress.
    const el = app!.querySelector("#status");
    const prior = el?.textContent?.trim() || "";
    const msg = String(err);
    setStatus(prior && prior !== msg ? `${msg} ‖ ${prior}` : msg, "err");
  }
}

async function disconnect(): Promise<void> {
  abort?.abort();
  abort = null;
  if (am520) {
    try {
      await am520.transport.close();
    } catch {
      /* ignore */
    }
  }
  if (session7545) {
    try {
      await session7545.close();
    } catch {
      /* ignore */
    }
  }
  am520 = null;
  session7545 = null;
  identityLabel = null;
  displayLogs = [];
  am520Catalog = [];
  catalog7545 = [];
  selected.clear();
  render();
}

async function onCatalog(): Promise<void> {
  abort = new AbortController();
  setStatus("掃描目錄…");
  setProgress(0);
  try {
    if (instrument === "am520") {
      if (!am520) return;
      am520Catalog = await catalogLogs(am520.transport, am520.identity.qo, {
        onProgress: (info) => {
          setProgress(Math.min(99, ((info.logIndex + 1) / 100) * 100));
          setStatus(`掃描 log ${info.logIndexPad}`);
        },
      });
      displayLogs = am520Catalog.map((info) => ({
        logIndex: info.logIndex,
        name: info.label || `log${info.logIndexPad}`,
        occupied: info.occupied && info.sampleCount !== 0,
        detail:
          info.sampleCount != null
            ? `n=${info.sampleCount}${info.startedAt ? ` · ${info.startedAt}` : ""}`
            : info.startedAt || "—",
      }));
      selected = new Set(displayLogs.filter((h) => h.occupied).map((h) => h.logIndex));
      setStatus(`目錄完成：${selected.size} 筆有資料 / 掃過 ${am520Catalog.length}`, "ok");
      render();
      return;
    }

    if (!session7545) return;
    catalog7545 = await runCatalog(session7545, {
      signal: abort.signal,
      onProgress: (p) => {
        setProgress(((p.logIndex + 1) / 100) * 100);
        setStatus(p.message || `掃描 ${p.logIndex}`);
      },
    });
    displayLogs = catalog7545.map((h) => ({
      logIndex: h.logIndex,
      name: h.name,
      occupied: h.occupied,
      detail: h.occupied ? String(h.sizeLike) : "—",
    }));
    selected = new Set(occupiedLogs(catalog7545).map((h) => h.logIndex));
    setStatus(
      `目錄完成：${occupiedLogs(catalog7545).length} 筆有資料 / ${catalog7545.length} slots`,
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
  abort = new AbortController();
  setStatus("下載中…");
  try {
    if (instrument === "am520") {
      if (!am520) return;
      const files: ReadyCsv[] = [];
      const summary: string[] = [];
      await withWakeLock(async () => {
        const targets = am520Catalog.filter((l) => selected.has(l.logIndex));
        let i = 0;
        for (const log of targets) {
          if (abort?.signal.aborted) throw new Error("已取消");
          i += 1;
          setStatus(`下載 AM520 log ${log.logIndexPad} (${i}/${targets.length})…`);
          setProgress((i / Math.max(1, targets.length)) * 90);
          const result = await downloadLog(am520!.transport, log, {
            onSample: (n) => setStatus(`log ${log.logIndexPad}: ${n} samples`),
          });
          if (result.endedWith === "skipped-empty") {
            summary.push(`${log.logIndexPad}:skip`);
            continue;
          }
          const built = buildCsvBlob(result.samples, {
            deviceModel: am520!.identity.model,
            serial: am520!.identity.serial,
            logIndex: log.logIndex,
            startedAt: log.startedAt,
          });
          files.push({ filename: built.filename, text: built.text, logIndex: log.logIndex });
          summary.push(`${log.logIndexPad}:${result.samples.length}${result.partial ? "*" : ""}`);
        }
      });
      csvFiles = files;
      setStatus(`下載完成 — ${summary.join(", ")}（* = partial）`, "ok");
      setProgress(100);
      render();
      return;
    }

    if (!session7545) return;
    const { downloads, csvFiles: files } = await runDownloadSelected(
      session7545,
      catalog7545,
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
    csvFiles = files.map((f: CsvFile) => ({
      filename: f.filename,
      text: f.text,
      logIndex: f.logIndex,
    }));
    const summary = downloads
      .map((d) => `${d.header.name}:${d.records.length}${d.partial ? "*" : ""}`)
      .join(", ");
    setStatus(`下載完成 — ${summary}（* = partial）。請對照 TrakPro 筆數。`, "ok");
    setProgress(100);
    render();
  } catch (err) {
    setStatus(String(err), "err");
  } finally {
    abort = null;
  }
}

async function onExport(): Promise<void> {
  try {
    if (instrument === "tsi7545") {
      await exportAllCsv(
        csvFiles.map((f) => ({
          filename: f.filename,
          text: f.text,
          logIndex: f.logIndex,
          rowCount: f.text.split(/\r?\n/).filter(Boolean).length - 1,
        })),
      );
    } else {
      for (const file of csvFiles) {
        await shareOrDownload(file);
      }
    }
    setStatus(`已觸發分享／下載 ${csvFiles.length} 個 CSV`, "ok");
  } catch (err) {
    setStatus(String(err), "err");
  }
}

async function shareOrDownload(file: ReadyCsv): Promise<void> {
  const blob = new Blob([file.text], { type: "text/csv;charset=utf-8" });
  const nav = navigator as Navigator & {
    share?: (data: ShareData) => Promise<void>;
    canShare?: (data: ShareData) => boolean;
  };
  try {
    const shareFile = new File([blob], file.filename, { type: "text/csv" });
    if (nav.canShare?.({ files: [shareFile] })) {
      await nav.share!({ files: [shareFile], title: file.filename });
      return;
    }
  } catch {
    /* fall through */
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.filename;
  a.click();
  URL.revokeObjectURL(url);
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

render();
