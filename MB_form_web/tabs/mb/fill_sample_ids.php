<?php
/**
 * Lab Sample ID fill (path A).
 * Upload a Field-filled .docx + first Sample ID → sequential IDs into Sample ID column.
 *
 * Strategies:
 *  1) Remaining ${sidN} / ${sidN__pM} macros → TemplateProcessor::setValue
 *  2) Already-filled Field export (macros replaced with '') → XML cell writer
 *     into Sample ID cells for rows whose Description is non-empty.
 *
 * PDF upload rejected (scanned PDFs not parseable).
 * PDF download: POST format=pdf (requires mb_pdf.php converter on host).
 */
error_reporting(E_ALL);
ini_set('display_errors', 0);

require __DIR__ . '/vendor/autoload.php';
require __DIR__ . '/mb_pdf.php';
use PhpOffice\PhpWord\TemplateProcessor;

const W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main';

function fail($msg, $code = 400) {
    http_response_code($code);
    header('Content-Type: text/plain; charset=utf-8');
    echo $msg;
    exit;
}

function h($s) {
    return htmlspecialchars((string) $s, ENT_QUOTES | ENT_XML1, 'UTF-8');
}

/**
 * Parse first Sample ID into prefix + digit run (preserve width).
 * e.g. W26090023 → prefix W, num 26090023, width 8
 *
 * @return array{prefix:string,num:string,width:int}|null
 */
function parse_sample_id($id) {
    $id = trim((string) $id);
    if ($id === '' || !preg_match('/^(.*?)(\d+)$/', $id, $m)) {
        return null;
    }
    return [
        'prefix' => $m[1],
        'num'    => $m[2],
        'width'  => strlen($m[2]),
    ];
}

function format_sample_id(array $parsed, $offset) {
    $n = (int) $parsed['num'] + (int) $offset;
    return $parsed['prefix'] . str_pad((string) $n, $parsed['width'], '0', STR_PAD_LEFT);
}

function is_macro_or_empty($text) {
    $t = trim((string) $text);
    if ($t === '') return true;
    return (bool) preg_match('/^\$\{[^}]+\}$/', $t);
}

function is_headerish($text) {
    $t = strtolower(trim((string) $text));
    if ($t === '') return false;
    $needles = [
        'sample id', 'sample description', 'description',
        'time of sampling', 'vol of air', 'plate colony', 'remarks', 'cfu',
    ];
    foreach ($needles as $n) {
        if (strpos($t, $n) !== false) return true;
    }
    return false;
}

// --- request ---
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    fail('POST multipart required: file + first_sample_id.');
}

$firstId = trim($_POST['first_sample_id'] ?? '');
$parsed  = parse_sample_id($firstId);
if (!$parsed) {
    fail('Invalid first Sample ID. Example: W26090023 (prefix + digits).');
}

$format = strtolower(trim((string) ($_POST['format'] ?? 'docx')));
if ($format !== 'docx' && $format !== 'pdf') {
    fail('format must be docx or pdf.');
}
if ($format === 'pdf') {
    $st = mb_pdf_status();
    if (!$st['available']) {
        fail('PDF conversion unavailable: ' . $st['hint'], 503);
    }
}

if (empty($_FILES['file']) || !is_uploaded_file($_FILES['file']['tmp_name'])) {
    fail('No file uploaded. Prefer a Field-filled .docx.');
}

$upload = $_FILES['file'];
if (!empty($upload['error'])) {
    fail('Upload error code: ' . $upload['error']);
}

$origName = (string) ($upload['name'] ?? 'upload');
$ext = strtolower(pathinfo($origName, PATHINFO_EXTENSION));

if ($ext === 'pdf') {
    fail(
        'PDF upload is not supported for Sample ID fill (scanned/image PDFs cannot be edited reliably). '
        . 'Please upload the Field Word .docx instead. Output may still be PDF via format=pdf.'
    );
}
if ($ext !== 'docx') {
    fail('Only .docx is accepted. Got: .' . ($ext !== '' ? $ext : '(none)'));
}

$tmpIn = $upload['tmp_name'];
$fh = fopen($tmpIn, 'rb');
$magic = $fh ? fread($fh, 4) : '';
if ($fh) fclose($fh);
// docx is a ZIP (PK\x03\x04); reject mislabeled PDFs
if ($magic === '%PDF') {
    fail(
        'File content looks like a PDF (even if renamed). '
        . 'Upload a real .docx from Field export. Scanned PDFs are rejected.'
    );
}
if (substr($magic, 0, 2) !== 'PK') {
    fail('File does not look like a .docx (ZIP) package.');
}

$work = tempnam(sys_get_temp_dir(), 'mblab') . '.docx';
if (!copy($tmpIn, $work)) fail('Could not stage upload.', 500);

try {
    $result = fill_sample_ids($work, $parsed);
} catch (Throwable $e) {
    @unlink($work);
    fail('Lab fill error: ' . $e->getMessage(), 500);
}

if ($format === 'pdf') {
    $workDir = dirname($work);
    try {
        $pdf = mb_pdf_convert($work, $workDir);
    } catch (Throwable $e) {
        @unlink($work);
        fail('PDF conversion failed: ' . $e->getMessage(), 500);
    }
    $st = mb_pdf_status();
    mb_pdf_stream($pdf, 'MB_Lab_SampleIDs.pdf', [
        'X-MB-Lab-Mode'   => $result['mode'],
        'X-MB-Lab-Count'  => (string) $result['count'],
        'X-MB-Pdf-Engine' => (string) $st['engine'],
    ], [$work]);
}

$outName = 'MB_Lab_SampleIDs.docx';
header('Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document');
header('Content-Disposition: attachment; filename="' . $outName . '"');
header('Content-Length: ' . filesize($work));
header('X-MB-Lab-Mode: ' . $result['mode']);
header('X-MB-Lab-Count: ' . $result['count']);
header('Cache-Control: no-cache');
readfile($work);
@unlink($work);
exit;

/**
 * @param array{prefix:string,num:string,width:int} $parsed
 * @return array{mode:string,count:int}
 */
function fill_sample_ids($docxPath, array $parsed) {
    $zip = new ZipArchive();
    if ($zip->open($docxPath) !== true) {
        throw new RuntimeException('Cannot open docx.');
    }
    $xml = $zip->getFromName('word/document.xml');
    $zip->close();
    if ($xml === false) {
        throw new RuntimeException('Missing word/document.xml.');
    }

    $hasSidMacros = (bool) preg_match('/\$\{sid\d+(?:__p\d+)?\}/', $xml);

    if ($hasSidMacros) {
        return fill_via_macros($docxPath, $parsed, $xml);
    }
    return fill_via_cells($docxPath, $parsed);
}

/**
 * Prefer TemplateProcessor when ${sidN} / ${sidN__pM} still present.
 * Only fill slots whose matching desc is already a real value (not empty / not macro).
 *
 * @param array{prefix:string,num:string,width:int} $parsed
 * @return array{mode:string,count:int}
 */
function fill_via_macros($docxPath, array $parsed, $xml) {
    if (!preg_match_all('/\$\{(sid(\d+)(?:__p(\d+))?)\}/', $xml, $matches, PREG_SET_ORDER)) {
        return fill_via_cells($docxPath, $parsed);
    }

    // Build desc lookup from current XML (macro or replaced text is harder;
    // for remaining-macro docs, detect ${descN} still present vs replaced).
    $descFilled = [];
    // After Field clone, names are descN__pM. Raw template: descN.
    if (preg_match_all('/\$\{(desc(\d+)(?:__p(\d+))?)\}/', $xml, $dm)) {
        foreach ($dm[1] as $name) {
            $descFilled[$name] = false; // still a macro → not filled
        }
    }
    // Heuristic: if a desc macro is GONE, Field (or user) replaced it.
    // Collect all sid slots; pair with desc of same N/page.
    $slots = [];
    foreach ($matches as $m) {
        $full = $m[1];           // sid1 or sid1__p2
        $row  = (int) $m[2];
        $page = isset($m[3]) && $m[3] !== '' ? (int) $m[3] : 1;
        $descName = isset($m[3]) && $m[3] !== '' ? "desc{$row}__p{$page}" : "desc{$row}";
        $slots[] = [
            'sid'  => $full,
            'row'  => $row,
            'page' => $page,
            'desc' => $descName,
        ];
    }

    // Sort by page then row
    usort($slots, function ($a, $b) {
        if ($a['page'] !== $b['page']) return $a['page'] - $b['page'];
        return $a['row'] - $b['row'];
    });

    // Determine filled descriptions via cell parse (authoritative for Field output
    // that somehow still has sid macros, and for mixed docs).
    $filledFlags = detect_filled_desc_flags($docxPath);

    $tpl = new TemplateProcessor($docxPath);
    $ids = [];
    $offset = 0;

    foreach ($slots as $slot) {
        $key = $slot['page'] . ':' . $slot['row'];
        $use = false;
        if (isset($filledFlags[$key])) {
            $use = $filledFlags[$key];
        } else {
            // Fallback: if desc macro still listed as unfilled map → skip;
            // if desc macro absent from XML → treat as potentially filled.
            $descStillMacro = (bool) preg_match(
                '/\$\{' . preg_quote($slot['desc'], '/') . '\}/',
                $xml
            );
            $use = !$descStillMacro;
        }

        if (!$use) {
            // Clear leftover sid macro on unused rows
            try { $tpl->setValue($slot['sid'], ''); } catch (Throwable $e) { /* ignore */ }
            continue;
        }

        $id = format_sample_id($parsed, $offset);
        $ids[] = $id;
        $tpl->setValue($slot['sid'], h($id));
        $offset++;
    }

    if ($offset === 0) {
        // No paired descriptions — fall back to cell writer on a fresh copy path
        // (TemplateProcessor may have mutated temp files; save then cell-fill).
        $tmp = tempnam(sys_get_temp_dir(), 'mblabm') . '.docx';
        $tpl->saveAs($tmp);
        @unlink($docxPath);
        rename($tmp, $docxPath);
        return fill_via_cells($docxPath, $parsed);
    }

    $tmp = tempnam(sys_get_temp_dir(), 'mblabm') . '.docx';
    $tpl->saveAs($tmp);
    @unlink($docxPath);
    rename($tmp, $docxPath);

    return ['mode' => 'macros', 'count' => $offset];
}

/**
 * @return array<string,bool> map "page:row" => description filled?
 *         page is 1-based occurrence of Sample-ID tables / sections.
 */
function detect_filled_desc_flags($docxPath) {
    $rows = collect_data_rows($docxPath);
    $flags = [];
    foreach ($rows as $r) {
        $flags[$r['page'] . ':' . $r['row']] = $r['desc_filled'];
    }
    return $flags;
}

/**
 * Write Sample IDs into empty Sample ID cells for rows with Description text.
 *
 * @param array{prefix:string,num:string,width:int} $parsed
 * @return array{mode:string,count:int}
 */
function fill_via_cells($docxPath, array $parsed) {
    $zip = new ZipArchive();
    if ($zip->open($docxPath) !== true) {
        throw new RuntimeException('Cannot open docx for cell write.');
    }
    $xml = $zip->getFromName('word/document.xml');
    if ($xml === false) {
        $zip->close();
        throw new RuntimeException('Missing word/document.xml.');
    }

    $dom = new DOMDocument();
    $dom->preserveWhiteSpace = true;
    $prev = libxml_use_internal_errors(true);
    if (!$dom->loadXML($xml)) {
        libxml_use_internal_errors($prev);
        $zip->close();
        throw new RuntimeException('Invalid document.xml.');
    }
    libxml_clear_errors();
    libxml_use_internal_errors($prev);

    $xpath = new DOMXPath($dom);
    $xpath->registerNamespace('w', W_NS);

    $tables = $xpath->query('//w:tbl');
    $offset = 0;
    $page = 0;

    foreach ($tables as $tbl) {
        $trList = $xpath->query('./w:tr', $tbl);
        if (!$trList || $trList->length === 0) continue;

        $headerAt = -1;
        for ($i = 0; $i < $trList->length; $i++) {
            $cells = $xpath->query('./w:tc', $trList->item($i));
            if (!$cells || $cells->length < 2) continue;
            $c0 = cell_text($xpath, $cells->item(0));
            if (stripos($c0, 'Sample ID') !== false) {
                $headerAt = $i;
                break;
            }
        }
        if ($headerAt < 0) continue;

        $page++;
        $dataRow = 0;
        for ($i = $headerAt + 1; $i < $trList->length; $i++) {
            $cells = $xpath->query('./w:tc', $trList->item($i));
            if (!$cells || $cells->length < 2) continue;

            $sidText  = cell_text($xpath, $cells->item(0));
            $descText = cell_text($xpath, $cells->item(1));

            // Skip sub-header / legend rows
            if (is_headerish($sidText) || is_headerish($descText)) continue;
            // Time-only junk rows without description
            if (is_macro_or_empty($descText)) continue;

            $dataRow++;
            // Assign sequential IDs to every Description-filled row (overwrite blank / prior).
            $id = format_sample_id($parsed, $offset);
            set_cell_text($dom, $xpath, $cells->item(0), $id);
            $offset++;
        }
    }

    if ($offset === 0) {
        $zip->close();
        throw new RuntimeException(
            'No data rows with Sample Description found to assign Sample IDs. '
            . 'Upload a Field-filled form (desc/vol populated, Sample ID blank).'
        );
    }

    $newXml = $dom->saveXML();
    if ($newXml === false) {
        $zip->close();
        throw new RuntimeException('Failed to serialize document.xml.');
    }
    $zip->addFromString('word/document.xml', $newXml);
    $zip->close();

    return ['mode' => 'cells', 'count' => $offset];
}

/**
 * @return list<array{page:int,row:int,desc_filled:bool}>
 */
function collect_data_rows($docxPath) {
    $zip = new ZipArchive();
    if ($zip->open($docxPath) !== true) return [];
    $xml = $zip->getFromName('word/document.xml');
    $zip->close();
    if ($xml === false) return [];

    $dom = new DOMDocument();
    $prev = libxml_use_internal_errors(true);
    if (!$dom->loadXML($xml)) {
        libxml_use_internal_errors($prev);
        return [];
    }
    libxml_clear_errors();
    libxml_use_internal_errors($prev);

    $xpath = new DOMXPath($dom);
    $xpath->registerNamespace('w', W_NS);
    $out = [];
    $page = 0;

    foreach ($xpath->query('//w:tbl') as $tbl) {
        $trList = $xpath->query('./w:tr', $tbl);
        if (!$trList) continue;
        $headerAt = -1;
        for ($i = 0; $i < $trList->length; $i++) {
            $cells = $xpath->query('./w:tc', $trList->item($i));
            if (!$cells || $cells->length < 2) continue;
            if (stripos(cell_text($xpath, $cells->item(0)), 'Sample ID') !== false) {
                $headerAt = $i;
                break;
            }
        }
        if ($headerAt < 0) continue;
        $page++;
        $row = 0;
        for ($i = $headerAt + 1; $i < $trList->length; $i++) {
            $cells = $xpath->query('./w:tc', $trList->item($i));
            if (!$cells || $cells->length < 2) continue;
            $sidText  = cell_text($xpath, $cells->item(0));
            $descText = cell_text($xpath, $cells->item(1));
            if (is_headerish($sidText) || is_headerish($descText)) continue;
            $row++;
            $out[] = [
                'page' => $page,
                'row'  => $row,
                'desc_filled' => !is_macro_or_empty($descText),
            ];
        }
    }
    return $out;
}

function cell_text(DOMXPath $xpath, DOMNode $tc) {
    $parts = [];
    foreach ($xpath->query('.//w:t', $tc) as $t) {
        $parts[] = $t->textContent;
    }
    return trim(implode('', $parts));
}

function set_cell_text(DOMDocument $dom, DOMXPath $xpath, DOMNode $tc, $value) {
    $tNodes = $xpath->query('.//w:t', $tc);
    if ($tNodes && $tNodes->length > 0) {
        $tNodes->item(0)->nodeValue = $value;
        if ($tNodes->item(0) instanceof DOMElement) {
            $tNodes->item(0)->setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve');
        }
        for ($i = 1; $i < $tNodes->length; $i++) {
            $tNodes->item($i)->nodeValue = '';
        }
        return;
    }

    $ps = $xpath->query('./w:p', $tc);
    $p = ($ps && $ps->length) ? $ps->item(0) : null;
    if (!$p) {
        $p = $dom->createElementNS(W_NS, 'w:p');
        $tc->appendChild($p);
    }
    $r = $dom->createElementNS(W_NS, 'w:r');
    $t = $dom->createElementNS(W_NS, 'w:t');
    $t->setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve');
    $t->appendChild($dom->createTextNode($value));
    $r->appendChild($t);
    $p->appendChild($r);
}
