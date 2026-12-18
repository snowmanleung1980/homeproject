<?php
error_reporting(E_ALL);
ini_set('display_errors', 1);
header('Content-Type: text/plain; charset=utf-8');

require 'vendor/autoload.php';
use PhpOffice\PhpWord\TemplateProcessor;

const ROWS_PER_PAGE = 11;

// 假資料:14 個 sample -> 應該 2 頁
$samples = [];
for ($i = 1; $i <= 14; $i++) $samples[] = ['id' => "S$i", 'vol' => (100+$i)];

$total = count($samples);
$pages = (int) max(1, ceil($total / ROWS_PER_PAGE));
echo "Total=$total  Pages=$pages\n\n";

$tpl = new TemplateProcessor('TBC_template.docx');

echo "=== clone 前 ===\n";
print_r($tpl->getVariables());

$tpl->cloneBlock('page', $pages, true, true);

echo "\n=== clone 後(應該變成 page#1, jobNumber#1 之類) ===\n";
print_r($tpl->getVariables());

for ($p = 1; $p <= $pages; $p++) {
    $tpl->setValue("jobNumber#$p", "JOB$p");
    $tpl->setValue("date#$p", "2026-09-06");
    $tpl->setValue("client#$p", "TESTCLIENT");
    $tpl->setValue("sampler#$p", "SAS");
    $tpl->setValue("location#$p", "LAB$p");
    for ($r = 1; $r <= ROWS_PER_PAGE; $r++) {
        $idx = ($p-1)*ROWS_PER_PAGE + ($r-1);
        $s = $samples[$idx] ?? null;
        $tpl->setValue("id{$r}#{$p}",  $s ? $s['id']  : '');
        $tpl->setValue("vol{$r}#{$p}", $s ? $s['vol'] : '');
    }
}

$tpl->saveAs('debug_output.docx');
echo "\n\nSAVED -> debug_output.docx\n";