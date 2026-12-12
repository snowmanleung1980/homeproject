<?php
/**
 * Field MB form fill — pick template by sampler, fill header + descN/volN.
 * Sample ID macros (sidN) left blank for field export (Lab path A fills later).
 *
 * JSON body may include "format": "docx" | "pdf" (default docx).
 * PDF uses mb_pdf.php (LibreOffice soffice preferred; Word COM on Windows).
 */
error_reporting(E_ALL);
ini_set('display_errors', 0);

require __DIR__ . '/vendor/autoload.php';
require __DIR__ . '/mb_pdf.php';
use PhpOffice\PhpWord\TemplateProcessor;

const ROWS_PER_PAGE = 11;
const TEMPLATES_DIR = __DIR__ . '/../../templates';

/** @var array<string, array{file:string, needs_equipment?:bool, needs_client_ref?:bool}> */
const SAMPLER_TEMPLATES = [
    'qt30'   => ['file' => 'F-TBC-QT30-3.docx'],
    'mb2'    => ['file' => 'F-ABC-3.docx', 'needs_client_ref' => true],
    'sas'    => ['file' => 'F-TBC-8.docx', 'needs_equipment' => true],
    'settle' => ['file' => 'F-ABC-3.docx', 'needs_client_ref' => true],
];

function fail($msg, $code = 400) {
    http_response_code($code);
    header('Content-Type: text/plain; charset=utf-8');
    echo $msg;
    exit;
}

function h($s) {
    return htmlspecialchars((string) $s, ENT_QUOTES | ENT_XML1, 'UTF-8');
}

$raw = file_get_contents('php://input');
$input = json_decode($raw, true);
if (!$input) fail('No JSON received.');

$jobNumber = trim($input['job_number'] ?? '');
$date      = trim($input['date'] ?? '');
$client    = trim($input['client'] ?? '');
$sampler   = trim($input['sampler'] ?? '');
$location  = trim($input['location'] ?? '');
$equipment = trim($input['equipment'] ?? '');
$clientRef = trim($input['client_ref'] ?? '');
$samplerKey = strtolower(trim($input['sampler_key'] ?? ''));
$samples   = $input['samples'] ?? [];
$format    = strtolower(trim((string) ($input['format'] ?? 'docx')));
if ($format !== 'docx' && $format !== 'pdf') {
    fail('format must be docx or pdf.');
}

if (!is_array($samples) || count($samples) === 0) fail('Sample list is empty.');
if ($samplerKey === '' || !isset(SAMPLER_TEMPLATES[$samplerKey])) {
    fail('Unknown or missing sampler_key. Use qt30|mb2|sas|settle.');
}
if ($format === 'pdf') {
    $st = mb_pdf_status();
    if (!$st['available']) {
        fail('PDF conversion unavailable: ' . $st['hint'], 503);
    }
}

$meta = SAMPLER_TEMPLATES[$samplerKey];
$templatePath = TEMPLATES_DIR . '/' . $meta['file'];
if (!is_file($templatePath)) fail('Template not found: ' . $meta['file'], 500);

$total = count($samples);
$pages = (int) max(1, ceil($total / ROWS_PER_PAGE));

try {
    $tpl = new TemplateProcessor($templatePath);

    // Clear legacy page markers if present (new F-* templates omit them).
    try { $tpl->setValue('page', ''); } catch (Throwable $e) { /* ignore */ }
    try { $tpl->setValue('/page', ''); } catch (Throwable $e) { /* ignore */ }

    $ref  = new ReflectionClass($tpl);
    $prop = $ref->getProperty('tempDocumentMainPart');
    $prop->setAccessible(true);
    $xml  = $prop->getValue($tpl);

    $fix = $ref->getMethod('fixBrokenMacros');
    $fix->setAccessible(true);
    $xml = $fix->invoke($tpl, $xml);

    $bodyOpen = strpos($xml, '<w:body>');
    if ($bodyOpen === false) fail('No <w:body>.', 500);
    $contentStart = $bodyOpen + strlen('<w:body>');

    $sectStart = strrpos($xml, '<w:sectPr');
    if ($sectStart === false) fail('No <w:sectPr>.', 500);

    $head    = substr($xml, 0, $contentStart);
    $content = substr($xml, $contentStart, $sectStart - $contentStart);
    $tail    = substr($xml, $sectStart);

    $allPages = '';
    for ($p = 1; $p <= $pages; $p++) {
        $pblock = preg_replace_callback(
            '/\$\{([^}]+)\}/',
            function ($m) use ($p) {
                return '${' . $m[1] . '__p' . $p . '}';
            },
            $content
        );

        if ($p > 1) {
            if (strpos($pblock, '<w:pPr>') !== false) {
                $pblock = preg_replace('/<w:pPr>/', '<w:pPr><w:pageBreakBefore/>', $pblock, 1);
            } else {
                $pblock = preg_replace('/(<w:p\b[^>]*>)/', '$1<w:pPr><w:pageBreakBefore/></w:pPr>', $pblock, 1);
            }
        }

        $allPages .= $pblock;
    }

    $prop->setValue($tpl, $head . $allPages . $tail);

    $needsEquipment = !empty($meta['needs_equipment']);
    $needsClientRef = !empty($meta['needs_client_ref']);

    for ($p = 1; $p <= $pages; $p++) {
        $tpl->setValue("jobNumber__p$p", h($jobNumber));
        $tpl->setValue("date__p$p",      h($date));
        $tpl->setValue("client__p$p",    h($client));
        $tpl->setValue("sampler__p$p",   h($sampler));
        $tpl->setValue("location__p$p",  h($location));

        if ($needsEquipment) {
            $tpl->setValue("equipment__p$p", h($equipment));
        }
        if ($needsClientRef) {
            $tpl->setValue("clientRef__p$p", h($clientRef));
        }

        for ($r = 1; $r <= ROWS_PER_PAGE; $r++) {
            $idx = ($p - 1) * ROWS_PER_PAGE + ($r - 1);
            $s = $samples[$idx] ?? null;

            // Prefer desc; accept legacy id for older clients.
            $desc = '';
            $vol  = '';
            if ($s) {
                $desc = $s['desc'] ?? ($s['id'] ?? '');
                $vol  = $s['vol'] ?? '';
            }

            // Field export: Sample ID left blank (Lab page fills sidN later).
            $tpl->setValue("sid{$r}__p{$p}",  '');
            $tpl->setValue("desc{$r}__p{$p}", h($desc));
            $tpl->setValue("vol{$r}__p{$p}",  h($vol));
        }
    }

    $workDir = sys_get_temp_dir();
    $stem = 'mbfield_' . bin2hex(random_bytes(6));
    $tmp = $workDir . DIRECTORY_SEPARATOR . $stem . '.docx';
    $tpl->saveAs($tmp);

    if ($format === 'pdf') {
        try {
            $pdf = mb_pdf_convert($tmp, $workDir);
        } catch (Throwable $e) {
            @unlink($tmp);
            fail('PDF conversion failed: ' . $e->getMessage(), 500);
        }
        $st = mb_pdf_status();
        mb_pdf_stream($pdf, 'MB_Field_Form.pdf', [
            'X-MB-Pdf-Engine' => (string) $st['engine'],
        ], [$tmp]);
    }

    $outName = 'MB_Field_Form.docx';
    header('Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document');
    header('Content-Disposition: attachment; filename="' . $outName . '"');
    header('Content-Length: ' . filesize($tmp));
    header('Cache-Control: no-cache');
    readfile($tmp);
    @unlink($tmp);
    exit;

} catch (Throwable $e) {
    fail('PHPWord error: ' . $e->getMessage(), 500);
}
