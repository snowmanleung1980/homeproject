<?php
/**
 * Standalone docx → PDF export.
 * POST multipart: file (.docx) → stream PDF.
 * Also used as the conversion step after Field/Lab fill when format=pdf.
 *
 * Prefer calling fill_form.php / fill_sample_ids.php with format=pdf so
 * fill + convert stay one request; this endpoint is for converting an
 * already-filled Word file.
 */
error_reporting(E_ALL);
ini_set('display_errors', 0);

require __DIR__ . '/mb_pdf.php';

function fail($msg, $code = 400) {
    http_response_code($code);
    header('Content-Type: text/plain; charset=utf-8');
    echo $msg;
    exit;
}

if ($_SERVER['REQUEST_METHOD'] === 'GET') {
    header('Content-Type: application/json; charset=utf-8');
    $status = mb_pdf_status();
    unset($status['candidates']);
    echo json_encode($status, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    exit;
}

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    fail('POST multipart with file=.docx required (or GET for status).');
}

$status = mb_pdf_status();
if (!$status['available']) {
    fail('PDF conversion unavailable: ' . $status['hint'], 503);
}

if (empty($_FILES['file']) || !is_uploaded_file($_FILES['file']['tmp_name'])) {
    fail('No .docx file uploaded.');
}

$upload = $_FILES['file'];
if (!empty($upload['error'])) {
    fail('Upload error code: ' . $upload['error']);
}

$origName = (string) ($upload['name'] ?? 'document.docx');
$ext = strtolower(pathinfo($origName, PATHINFO_EXTENSION));
if ($ext !== 'docx') {
    fail('Only .docx is accepted for PDF conversion.');
}

$fh = fopen($upload['tmp_name'], 'rb');
$magic = $fh ? fread($fh, 4) : '';
if ($fh) fclose($fh);
if (substr($magic, 0, 2) !== 'PK') {
    fail('File does not look like a .docx (ZIP) package.');
}

$workDir = sys_get_temp_dir();
$stem = 'mbpdf_' . bin2hex(random_bytes(6));
$docx = $workDir . DIRECTORY_SEPARATOR . $stem . '.docx';
if (!copy($upload['tmp_name'], $docx)) {
    fail('Could not stage upload.', 500);
}

try {
    $pdf = mb_pdf_convert($docx, $workDir);
} catch (Throwable $e) {
    @unlink($docx);
    fail('PDF conversion failed: ' . $e->getMessage(), 500);
}

$base = preg_replace('/\.docx$/i', '', $origName);
$outName = ($base !== '' ? $base : 'MB_Form') . '.pdf';

mb_pdf_stream($pdf, $outName, [
    'X-MB-Pdf-Engine' => (string) $status['engine'],
], [$docx]);
