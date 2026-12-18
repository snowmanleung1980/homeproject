<?php
header('Content-Type: text/plain; charset=utf-8');
$zip = new ZipArchive();
$zip->open('TBC_template.docx');
$xml = $zip->getFromName('word/document.xml');
$zip->close();

// 搵所有含 "page" 或 "jobNumber" 嘅 <w:t> 段落文字
echo "=== 各種連續字串測試 ===\n";
foreach (['${page}','${/page}','page}','jobNumber','${jobNumber}','${'] as $needle) {
    echo str_pad($needle, 15) . ": " . (strpos($xml,$needle)!==false ? "有 ✅" : "冇 ❌") . "\n";
}

// 抽出所有 <w:t>...</w:t> 入面含 $ 或 { 或 page 或 job 嘅
echo "\n=== 含 \$ / { / page / job 嘅 w:t 內容 ===\n";
if (preg_match_all('/<w:t[^>]*>(.*?)<\/w:t>/s', $xml, $m)) {
    foreach ($m[1] as $t) {
        if (preg_match('/[\${}]|page|job|id\d|vol/i', $t)) {
            echo "[" . $t . "]\n";
        }
    }
}