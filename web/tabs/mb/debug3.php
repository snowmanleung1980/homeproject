<?php
error_reporting(E_ALL);
ini_set('display_errors', 1);
header('Content-Type: text/plain; charset=utf-8');

require 'vendor/autoload.php';
use PhpOffice\PhpWord\TemplateProcessor;

$tpl = new TemplateProcessor('TBC_template.docx');
$ref = new ReflectionClass($tpl);

// 攞原始 XML
$prop = $ref->getProperty('tempDocumentMainPart');
$prop->setAccessible(true);
$xml = $prop->getValue($tpl);

echo "=== 原始 XML 搜尋 ===\n";
foreach (['${page}','${/page}'] as $n) {
    echo "$n : " . (strpos($xml,$n)!==false?"有":"冇") . "\n";
}

// 睇 TemplateProcessor 有咩 method 含 "fix" 或 "Macro"
echo "\n=== 相關 method ===\n";
foreach ($ref->getMethods() as $m) {
    if (stripos($m->name,'fix')!==false || stripos($m->name,'macro')!==false || stripos($m->name,'ensure')!==false) {
        echo $m->name . "\n";
    }
}

// 嘗試叫 PHPWord 內建修復
echo "\n=== 用內建 fixBrokenMacros 後 ===\n";
try {
    $fix = $ref->getMethod('fixBrokenMacros');
    $fix->setAccessible(true);
    $fixed = $fix->invoke($tpl, $xml);
    foreach (['${page}','${/page}'] as $n) {
        echo "$n : " . (strpos($fixed,$n)!==false?"有 ✅":"冇 ❌") . "\n";
    }
} catch (Throwable $e) {
    echo "fixBrokenMacros error: " . $e->getMessage() . "\n";
}

// 直接搵 body 入面 page 附近嘅 w:t
echo "\n=== 含 'pag' 嘅 w:t ===\n";
if (preg_match_all('/<w:t[^>]*>(.*?)<\/w:t>/s', $xml, $m)) {
    foreach ($m[1] as $t) {
        if (stripos($t,'pag')!==false) echo "[$t]\n";
    }
}

// 搵最頂 ${page} 段落原始樣(body 開頭)
echo "\n=== body 頭 800 字 ===\n";
$bp = strpos($xml,'<w:body>');
echo substr($xml, $bp, 800);