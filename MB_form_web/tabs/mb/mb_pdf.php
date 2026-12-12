<?php
/**
 * Shared docx → PDF conversion for MB Field / Lab.
 *
 * Engines (first match wins):
 *  1) LibreOffice / soffice (preferred on Synology NAS)
 *  2) Microsoft Word via PowerShell ExportAsFixedFormat (Windows local / OpenAndRepair)
 *
 * Optional override: pdf_config.local.php returning ['soffice' => '/path/to/soffice'].
 * Or env MB_PDF_SOFFICE.
 */

/**
 * @return array{soffice:?string,timeout:int,disable_word:bool}
 */
function mb_pdf_config() {
    static $cfg = null;
    if ($cfg !== null) return $cfg;

    $cfg = [
        'soffice'      => null,
        'timeout'      => 120,
        'disable_word' => false,
    ];

    $env = getenv('MB_PDF_SOFFICE');
    if (is_string($env) && trim($env) !== '') {
        $cfg['soffice'] = trim($env);
    }

    $local = __DIR__ . '/pdf_config.local.php';
    if (is_file($local)) {
        $extra = include $local;
        if (is_array($extra)) {
            $cfg = array_merge($cfg, $extra);
        }
    }

    return $cfg;
}

/**
 * @return list<string>
 */
function mb_pdf_soffice_candidates() {
    $cfg = mb_pdf_config();
    $list = [];
    if (!empty($cfg['soffice'])) {
        $list[] = (string) $cfg['soffice'];
    }

    // Linux / Synology / Docker wrapper paths
    $list = array_merge($list, [
        '/usr/bin/soffice',
        '/usr/bin/libreoffice',
        '/usr/lib/libreoffice/program/soffice',
        '/usr/local/bin/soffice',
        '/volume1/@appstore/libreoffice/bin/soffice',
        '/opt/bin/soffice',
        __DIR__ . '/bin/soffice',
        __DIR__ . '/bin/soffice.sh',
    ]);

    // Windows LibreOffice installs
    $list = array_merge($list, [
        'C:\\Program Files\\LibreOffice\\program\\soffice.exe',
        'C:\\Program Files (x86)\\LibreOffice\\program\\soffice.exe',
    ]);

    // PATH lookup
    foreach (['soffice', 'libreoffice', 'soffice.exe'] as $cmd) {
        $found = mb_pdf_which($cmd);
        if ($found) $list[] = $found;
    }

    // unique preserve order
    $out = [];
    $seen = [];
    foreach ($list as $p) {
        $p = (string) $p;
        if ($p === '' || isset($seen[$p])) continue;
        $seen[$p] = true;
        $out[] = $p;
    }
    return $out;
}

function mb_pdf_which($cmd) {
    $isWin = strtoupper(substr(PHP_OS, 0, 3)) === 'WIN';
    if ($isWin) {
        $out = [];
        @exec('where ' . escapeshellarg($cmd) . ' 2>NUL', $out, $code);
        if ($code === 0 && !empty($out[0])) return trim($out[0]);
        return null;
    }
    $out = [];
    @exec('command -v ' . escapeshellarg($cmd) . ' 2>/dev/null', $out, $code);
    if ($code === 0 && !empty($out[0])) return trim($out[0]);
    return null;
}

function mb_pdf_find_soffice() {
    foreach (mb_pdf_soffice_candidates() as $path) {
        if (@is_file($path) || (@is_link($path) && @is_file($path))) {
            return $path;
        }
        // Wrapper scripts may be executable without is_file quirks on some mounts
        if (@is_executable($path)) {
            return $path;
        }
    }
    return null;
}

function mb_pdf_word_ps1_path() {
    return __DIR__ . '/pdf_convert_word.ps1';
}

function mb_pdf_word_available() {
    $cfg = mb_pdf_config();
    if (!empty($cfg['disable_word'])) return false;
    if (strtoupper(substr(PHP_OS, 0, 3)) !== 'WIN') return false;
    if (!is_file(mb_pdf_word_ps1_path())) return false;
    // powershell + Word COM presence is checked lightly; full convert is the real test
    $ps = mb_pdf_which('powershell') ?: mb_pdf_which('powershell.exe');
    if (!$ps) {
        $guess = 'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe';
        if (!is_file($guess)) return false;
    }
    return true;
}

/**
 * Optional Gotenberg base URL from pdf_config.local.php / env (NAS Docker path).
 */
function mb_pdf_gotenberg_url() {
    $env = getenv('MB_PDF_GOTENBERG_URL');
    if (is_string($env) && trim($env) !== '') {
        return rtrim(trim($env), '/');
    }
    $cfg = mb_pdf_config();
    if (!empty($cfg['gotenberg_url']) && is_string($cfg['gotenberg_url'])) {
        return rtrim(trim($cfg['gotenberg_url']), '/');
    }
    return 'http://127.0.0.1:3100';
}

/**
 * True when Gotenberg (LibreOffice HTTP) answers /health.
 */
function mb_pdf_gotenberg_up() {
    $url = mb_pdf_gotenberg_url() . '/health';
    if (function_exists('curl_init')) {
        $ch = curl_init($url);
        curl_setopt_array($ch, [
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 2,
            CURLOPT_TIMEOUT => 2,
        ]);
        $body = curl_exec($ch);
        $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
        curl_close($ch);
        return $code >= 200 && $code < 300 && is_string($body) && $body !== '';
    }
    $ctx = stream_context_create(['http' => ['timeout' => 2, 'ignore_errors' => true]]);
    $body = @file_get_contents($url, false, $ctx);
    return is_string($body) && $body !== '' && strpos($body, 'up') !== false;
}

/**
 * @return array{available:bool,engine:?string,detail:string,hint:string,candidates:list<string>}
 */
function mb_pdf_status() {
    $soffice = mb_pdf_find_soffice();
    if ($soffice) {
        $isWrapper = (bool) preg_match('/soffice\.sh$/i', $soffice);
        // Synology wrapper talks to Gotenberg; require /health so UI stays disabled until container is up.
        if ($isWrapper && !mb_pdf_gotenberg_up()) {
            return [
                'available'  => false,
                'engine'     => null,
                'detail'     => 'Wrapper found but Gotenberg is down: ' . mb_pdf_gotenberg_url(),
                'hint'       => 'Start Container Manager project /volume1/docker/mb-libreoffice (mb-gotenberg on 127.0.0.1:3100), or run install.sh as root via Task Scheduler. See docs/nas-libreoffice-install.md.',
                'candidates' => mb_pdf_soffice_candidates(),
            ];
        }
        return [
            'available'  => true,
            'engine'     => 'soffice',
            'detail'     => $soffice,
            'hint'       => 'LibreOffice soffice ready.',
            'candidates' => mb_pdf_soffice_candidates(),
        ];
    }

    if (mb_pdf_word_available()) {
        return [
            'available'  => true,
            'engine'     => 'word-com',
            'detail'     => mb_pdf_word_ps1_path(),
            'hint'       => 'Windows Word COM fallback ready (local). Install LibreOffice on Synology for NAS.',
            'candidates' => mb_pdf_soffice_candidates(),
        ];
    }

    return [
        'available'  => false,
        'engine'     => null,
        'detail'     => 'No soffice / Word converter found.',
        'hint'       => 'Install LibreOffice on the NAS (Docker/Entware) and set pdf_config.local.php soffice path, or ensure PHP can exec soffice. See docs/pdf-export-progress.md.',
        'candidates' => mb_pdf_soffice_candidates(),
    ];
}

/**
 * Convert a .docx on disk to PDF. Returns absolute path of the PDF.
 * Caller must unlink both input and output when done.
 *
 * @throws RuntimeException
 */
function mb_pdf_convert($docxPath, $outdir = null) {
    if (!is_file($docxPath)) {
        throw new RuntimeException('DOCX not found for PDF conversion.');
    }
    $outdir = $outdir ?: dirname($docxPath);
    if (!is_dir($outdir) || !is_writable($outdir)) {
        throw new RuntimeException('PDF output directory not writable: ' . $outdir);
    }

    $status = mb_pdf_status();
    if (!$status['available']) {
        throw new RuntimeException(
            'PDF conversion unavailable: ' . $status['detail'] . ' — ' . $status['hint']
        );
    }

    if ($status['engine'] === 'soffice') {
        return mb_pdf_convert_soffice($docxPath, $outdir, $status['detail']);
    }
    if ($status['engine'] === 'word-com') {
        return mb_pdf_convert_word($docxPath, $outdir);
    }

    throw new RuntimeException('Unknown PDF engine: ' . (string) $status['engine']);
}

function mb_pdf_convert_soffice($docxPath, $outdir, $soffice) {
    $cfg = mb_pdf_config();
    $timeout = max(30, (int) ($cfg['timeout'] ?? 120));

    $cmd = [
        $soffice,
        '--headless',
        '--nologo',
        '--nofirststartwizard',
        '--norestore',
        '--convert-to', 'pdf',
        '--outdir', $outdir,
        $docxPath,
    ];

    $result = mb_pdf_run($cmd, $timeout);
    $base = pathinfo($docxPath, PATHINFO_FILENAME);
    $pdf  = rtrim($outdir, DIRECTORY_SEPARATOR) . DIRECTORY_SEPARATOR . $base . '.pdf';

    if (!is_file($pdf) || filesize($pdf) < 5) {
        $err = trim($result['stdout'] . "\n" . $result['stderr']);
        throw new RuntimeException(
            'soffice did not produce PDF (exit ' . $result['code'] . '). ' . $err
        );
    }
    if (!mb_pdf_looks_like_pdf($pdf)) {
        @unlink($pdf);
        throw new RuntimeException('soffice output is not a PDF.');
    }
    return $pdf;
}

function mb_pdf_convert_word($docxPath, $outdir) {
    $cfg = mb_pdf_config();
    $timeout = max(30, (int) ($cfg['timeout'] ?? 120));
    $ps1 = mb_pdf_word_ps1_path();
    $pdf = rtrim($outdir, DIRECTORY_SEPARATOR) . DIRECTORY_SEPARATOR
         . pathinfo($docxPath, PATHINFO_FILENAME) . '.pdf';

    $ps = mb_pdf_which('powershell')
        ?: mb_pdf_which('powershell.exe')
        ?: 'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe';

    $cmd = [
        $ps,
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy', 'Bypass',
        '-File', $ps1,
        '-DocxPath', $docxPath,
        '-PdfPath', $pdf,
    ];

    $result = mb_pdf_run($cmd, $timeout);
    if (!is_file($pdf) || filesize($pdf) < 5) {
        $err = trim($result['stdout'] . "\n" . $result['stderr']);
        throw new RuntimeException(
            'Word COM conversion failed (exit ' . $result['code'] . '). ' . $err
        );
    }
    if (!mb_pdf_looks_like_pdf($pdf)) {
        @unlink($pdf);
        throw new RuntimeException('Word COM output is not a PDF.');
    }
    return $pdf;
}

function mb_pdf_looks_like_pdf($path) {
    $fh = @fopen($path, 'rb');
    if (!$fh) return false;
    $magic = fread($fh, 4);
    fclose($fh);
    return $magic === '%PDF';
}

/**
 * @param list<string> $cmd
 * @return array{code:int,stdout:string,stderr:string}
 */
function mb_pdf_run(array $cmd, $timeout) {
    if (!function_exists('proc_open')) {
        throw new RuntimeException('PHP proc_open is disabled; cannot run PDF converter.');
    }

    $descriptors = [
        0 => ['pipe', 'r'],
        1 => ['pipe', 'w'],
        2 => ['pipe', 'w'],
    ];

    $proc = @proc_open($cmd, $descriptors, $pipes, null, null, ['bypass_shell' => true]);
    if (!is_resource($proc)) {
        // Fallback: shell string (some Synology PHP builds)
        $line = '';
        foreach ($cmd as $i => $part) {
            $line .= ($i ? ' ' : '') . escapeshellarg($part);
        }
        $proc = @proc_open($line, $descriptors, $pipes);
    }
    if (!is_resource($proc)) {
        throw new RuntimeException('Failed to start PDF converter process.');
    }

    fclose($pipes[0]);
    stream_set_blocking($pipes[1], false);
    stream_set_blocking($pipes[2], false);

    $stdout = '';
    $stderr = '';
    $start  = time();
    $timedOut = false;

    while (true) {
        $status = proc_get_status($proc);
        $stdout .= stream_get_contents($pipes[1]);
        $stderr .= stream_get_contents($pipes[2]);
        if (!$status['running']) {
            $code = (int) $status['exitcode'];
            break;
        }
        if ((time() - $start) >= $timeout) {
            $timedOut = true;
            proc_terminate($proc, 9);
            $code = -1;
            break;
        }
        usleep(100000);
    }

    $stdout .= stream_get_contents($pipes[1]);
    $stderr .= stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    proc_close($proc);

    if ($timedOut) {
        throw new RuntimeException('PDF conversion timed out after ' . $timeout . 's.');
    }

    return ['code' => $code, 'stdout' => $stdout, 'stderr' => $stderr];
}

/**
 * Stream a PDF download and unlink temp paths.
 *
 * @param list<string> $cleanup
 */
function mb_pdf_stream($pdfPath, $downloadName, array $extraHeaders = [], array $cleanup = []) {
    header('Content-Type: application/pdf');
    header('Content-Disposition: attachment; filename="' . $downloadName . '"');
    header('Content-Length: ' . filesize($pdfPath));
    header('Cache-Control: no-cache');
    foreach ($extraHeaders as $k => $v) {
        header($k . ': ' . $v);
    }
    readfile($pdfPath);
    foreach (array_merge([$pdfPath], $cleanup) as $p) {
        if ($p && is_file($p)) @unlink($p);
    }
    exit;
}
