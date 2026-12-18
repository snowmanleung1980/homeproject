<?php
error_reporting(E_ALL);
ini_set('display_errors', 0);

require __DIR__ . '/vendor/autoload.php';
use PhpOffice\PhpWord\TemplateProcessor;

const ROWS_PER_PAGE = 11;
const TEMPLATE = __DIR__ . '/TBC_template.docx';

function fail($msg, $code = 400) {
    http_response_code($code);
    header('Content-Type: text/plain; charset=utf-8');
    echo $msg; exit;
}

$raw = file_get_contents('php://input');
$input = json_decode($raw, true);
if (!$input) fail("No JSON received.");
if (!file_exists(TEMPLATE)) fail("Template not found.", 500);

$jobNumber = trim($input['job_number'] ?? '');
$date      = trim($input['date']       ?? '');
$client    = trim($input['client']     ?? '');
$sampler   = trim($input['sampler']    ?? '');
$location  = trim($input['location']   ?? '');
$samples   = $input['samples'] ?? [];
if (!is_array($samples) || count($samples) === 0) fail("Sample list is empty.");

$total = count($samples);
$pages = (int) max(1, ceil($total / ROWS_PER_PAGE));

try {
    $tpl = new TemplateProcessor(TEMPLATE);

    // 1) 清走 header/footer 嘅 ${page}/${/page} marker
    $tpl->setValue('page', '');
    $tpl->setValue('/page', '');

    // 2) 攞 document.xml (body)
    $ref  = new ReflectionClass($tpl);
    $prop = $ref->getProperty('tempDocumentMainPart');
    $prop->setAccessible(true);
    $xml  = $prop->getValue($tpl);

    // 用 PHPWord 內建方法修復被 Word 拆散嘅 macro
    $fix = $ref->getMethod('fixBrokenMacros');
    $fix->setAccessible(true);
    $xml = $fix->invoke($tpl, $xml);

    // 3) 切出 body 內容(<w:body> 之後 ~ 最後 <w:sectPr> 之前)
    $bodyOpen = strpos($xml, '<w:body>');
    if ($bodyOpen === false) fail("No <w:body>.", 500);
    $contentStart = $bodyOpen + strlen('<w:body>');

    $sectStart = strrpos($xml, '<w:sectPr');
    if ($sectStart === false) fail("No <w:sectPr>.", 500);

    $head    = substr($xml, 0, $contentStart);          // ...<w:body>
    $content = substr($xml, $contentStart, $sectStart - $contentStart); // 一頁內容
    $tail    = substr($xml, $sectStart);                // <w:sectPr>...</w:body>...

// 4) 複製 content N 次,每份變數改名 __pN
    //    第 2 頁起,喺 block 第一個段落加「段前分頁」,避免產生空白頁
    $allPages = '';
    for ($p = 1; $p <= $pages; $p++) {
        $pblock = preg_replace_callback(
            '/\$\{([^}]+)\}/',
            function ($m) use ($p) { return '${' . $m[1] . '__p' . $p . '}'; },
            $content
        );

        if ($p > 1) {
            // 喺第一個 <w:pPr> 內插入 <w:pageBreakBefore/>
            if (strpos($pblock, '<w:pPr>') !== false) {
                $pblock = preg_replace('/<w:pPr>/', '<w:pPr><w:pageBreakBefore/>', $pblock, 1);
            } else {
                // 第一個段落冇 pPr,喺第一個 <w:p ...> 後插入
                $pblock = preg_replace('/(<w:p\b[^>]*>)/', '$1<w:pPr><w:pageBreakBefore/></w:pPr>', $pblock, 1);
            }
        }

        $allPages .= $pblock;
    }

    $prop->setValue($tpl, $head . $allPages . $tail);

    // 5) 逐頁填值
    for ($p = 1; $p <= $pages; $p++) {
        $tpl->setValue("jobNumber__p$p", htmlspecialchars($jobNumber, ENT_QUOTES));
        $tpl->setValue("date__p$p",      htmlspecialchars($date,      ENT_QUOTES));
        $tpl->setValue("client__p$p",    htmlspecialchars($client,    ENT_QUOTES));
        $tpl->setValue("sampler__p$p",   htmlspecialchars($sampler,   ENT_QUOTES));
        $tpl->setValue("location__p$p",  htmlspecialchars($location,  ENT_QUOTES));

        for ($r = 1; $r <= ROWS_PER_PAGE; $r++) {
            $idx = ($p - 1) * ROWS_PER_PAGE + ($r - 1);
            $s = $samples[$idx] ?? null;
            $id  = $s ? htmlspecialchars($s['id']  ?? '', ENT_QUOTES) : '';
            $vol = $s ? htmlspecialchars($s['vol'] ?? '', ENT_QUOTES) : '';
            $tpl->setValue("id{$r}__p{$p}",  $id);
            $tpl->setValue("vol{$r}__p{$p}", $vol);
        }
    }

    $tmp = tempnam(sys_get_temp_dir(), 'tbc') . '.docx';
    $tpl->saveAs($tmp);

    header('Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document');
    header('Content-Disposition: attachment; filename="TBC_Report.docx"');
    header('Content-Length: ' . filesize($tmp));
    header('Cache-Control: no-cache');
    readfile($tmp);
    unlink($tmp);
    exit;

} catch (Throwable $e) {
    fail("PHPWord error: " . $e->getMessage(), 500);
}