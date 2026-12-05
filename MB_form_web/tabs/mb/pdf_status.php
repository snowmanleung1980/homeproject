<?php
/**
 * PDF converter availability for Field / Lab UI.
 * GET → JSON { available, engine, detail, hint }
 */
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

require __DIR__ . '/mb_pdf.php';

$status = mb_pdf_status();
// Keep response small for the browser; omit long candidate list unless ?debug=1
if (empty($_GET['debug'])) {
    unset($status['candidates']);
}
echo json_encode($status, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
