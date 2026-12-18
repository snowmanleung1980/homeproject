<?php
/**
 * Create Delivery Order export (Excel or PDF).
 * POST JSON:
 * {
 *   format: "xlsx"|"pdf",
 *   mode: "duplicate"|"two_orders",
 *   order1: { type, request_by, request_date, delivery_date, company_id, contact_id, content, remarks, ...overrides },
 *   order2: { ... }  // required for two_orders; ignored for duplicate
 * }
 * No DO history — allocates Delivery Order-yyyymmdd-# and streams file.
 */
error_reporting(E_ALL);
ini_set('display_errors', 0);

require_once __DIR__ . '/lib_paths.php';
require_once __DIR__ . '/xlsx_fill.php';

function fail($msg, $code = 400) {
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['ok' => false, 'error' => $msg], JSON_UNESCAPED_UNICODE);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') === 'GET') {
    header('Content-Type: application/json; charset=utf-8');
    $pdfOk = false;
    $detail = '';
    try {
        $url = 'http://127.0.0.1:3100/health';
        $local = dirname(__DIR__) . '/mb/pdf_config.local.php';
        if (is_file($local)) {
            $cfg = include $local;
            if (is_array($cfg) && !empty($cfg['gotenberg_url'])) {
                $url = rtrim($cfg['gotenberg_url'], '/') . '/health';
            }
        }
        if (function_exists('curl_init')) {
            $ch = curl_init($url);
            curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_CONNECTTIMEOUT => 2, CURLOPT_TIMEOUT => 2]);
            $body = curl_exec($ch);
            $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
            curl_close($ch);
            $pdfOk = $code >= 200 && $code < 300 && is_string($body);
            $detail = $pdfOk ? 'Gotenberg up' : 'Gotenberg down';
        }
    } catch (Throwable $e) {
        $detail = $e->getMessage();
    }
    echo json_encode([
        'ok' => true,
        'template' => is_file(delivery_template_path()),
        'pdf_available' => $pdfOk,
        'pdf_detail' => $detail,
    ], JSON_UNESCAPED_UNICODE);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    fail('POST JSON required.', 405);
}

$raw = file_get_contents('php://input');
$body = json_decode($raw ?: '', true);
if (!is_array($body)) fail('Invalid JSON body.');

$format = strtolower((string) ($body['format'] ?? 'xlsx'));
if ($format !== 'xlsx' && $format !== 'pdf') fail('format must be xlsx or pdf.');

$mode = strtolower((string) ($body['mode'] ?? 'duplicate'));
if ($mode !== 'duplicate' && $mode !== 'two_orders') fail('mode must be duplicate or two_orders.');

$contactsData = delivery_json_read(delivery_contacts_path(), ['companies' => []]);
$companies = $contactsData['companies'] ?? [];
$byId = [];
foreach ($companies as $co) {
    $byId[$co['id']] = $co;
}

function resolve_order($input, $byId) {
    if (!is_array($input)) return null;
    $co = null;
    $cid = (string) ($input['company_id'] ?? '');
    if ($cid !== '' && isset($byId[$cid])) $co = $byId[$cid];

    $companyName = trim((string) ($input['company'] ?? ''));
    if ($companyName === '' && $co) $companyName = $co['name'];

    $contactName = trim((string) ($input['contact'] ?? ''));
    $tel = trim((string) ($input['tel'] ?? ''));
    $address = trim((string) ($input['address'] ?? ''));

    if ($co) {
        if ($address === '') $address = DeliveryXlsxFill::resolveAddress($co);
        $ctId = (string) ($input['contact_id'] ?? '');
        $picked = null;
        foreach ($co['contacts'] ?? [] as $ct) {
            if ($ctId !== '' && ($ct['id'] ?? '') === $ctId) { $picked = $ct; break; }
        }
        if (!$picked) {
            foreach ($co['contacts'] ?? [] as $ct) {
                if (!empty($ct['is_default'])) { $picked = $ct; break; }
            }
        }
        if (!$picked && !empty($co['contacts'][0])) $picked = $co['contacts'][0];
        if ($picked) {
            if ($contactName === '') $contactName = (string) ($picked['name'] ?? '');
            if ($tel === '') $tel = (string) ($picked['tel'] ?? '');
        }
    }

    $type = strtolower((string) ($input['type'] ?? 'send'));
    if ($type !== 'pickup') $type = 'send';

    return [
        'type' => $type,
        'request_by' => trim((string) ($input['request_by'] ?? '')),
        'request_date' => trim((string) ($input['request_date'] ?? '')),
        'delivery_date' => trim((string) ($input['delivery_date'] ?? '')),
        'company' => $companyName,
        'address' => $address,
        'contact' => $contactName,
        'tel' => $tel,
        'content' => trim((string) ($input['content'] ?? '')),
        'remarks' => trim((string) ($input['remarks'] ?? '')),
    ];
}

$order1 = resolve_order($body['order1'] ?? null, $byId);
if (!$order1 || $order1['company'] === '') {
    fail('order1 with company is required.');
}

if ($mode === 'two_orders') {
    $order2 = resolve_order($body['order2'] ?? null, $byId);
    if (!$order2 || $order2['company'] === '') {
        fail('order2 with company is required for two_orders mode.');
    }
} else {
    $order2 = $order1;
}

try {
    $stem = delivery_next_do_stem();
} catch (Throwable $e) {
    fail('Sequence error: ' . $e->getMessage(), 500);
}

$workDir = sys_get_temp_dir();
$xlsxPath = $workDir . DIRECTORY_SEPARATOR . $stem . '.xlsx';
$filler = new DeliveryXlsxFill();
$filler->applyHalf(1, $order1);
$filler->applyHalf(2, $order2);

try {
    $filler->build(delivery_template_path(), $xlsxPath, $companies);
} catch (Throwable $e) {
    @unlink($xlsxPath);
    fail('Fill failed: ' . $e->getMessage(), 500);
}

if ($format === 'xlsx') {
    header('Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
    header('Content-Disposition: attachment; filename="' . rawurlencode($stem . '.xlsx') . '"');
    header('X-Delivery-Order-Name: ' . $stem);
    header('Cache-Control: no-store');
    readfile($xlsxPath);
    @unlink($xlsxPath);
    exit;
}

// PDF
try {
    $pdfPath = delivery_xlsx_to_pdf($xlsxPath, $workDir);
} catch (Throwable $e) {
    @unlink($xlsxPath);
    fail('PDF conversion failed: ' . $e->getMessage() . ' (Excel export still works.)', 503);
}
@unlink($xlsxPath);

header('Content-Type: application/pdf');
header('Content-Disposition: attachment; filename="' . rawurlencode($stem . '.pdf') . '"');
header('X-Delivery-Order-Name: ' . $stem);
header('Cache-Control: no-store');
readfile($pdfPath);
@unlink($pdfPath);
exit;
