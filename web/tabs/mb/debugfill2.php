<?php
error_reporting(E_ALL);
ini_set('display_errors', 1);
header('Content-Type: text/plain; charset=utf-8');

require 'vendor/autoload.php';
use PhpOffice\PhpWord\TemplateProcessor;

$samples = [];
for ($i = 1; $i <= 5; $i++) $samples[] = ['id' => "S$i", 'vol' => (100+$i)];

$tpl = new TemplateProcessor('TBC_template.docx');

// 先移除 page 標記(唔 clone)
$tpl->setValue('page', '');
$tpl->setValue('/page', '');

$tpl->setValue('jobNumber', 'JOB123');
$tpl->setValue('date', '2026-09-06');
$tpl->setValue('client', 'TESTCLIENT');
$tpl->setValue('sampler', 'SAS');
$tpl->setValue('location', 'LAB1');

for ($r = 1; $r <= 11; $r++) {
    $s = $samples[$r-1] ?? null;
    $tpl->setValue("id$r",  $s ? $s['id']  : '');
    $tpl->setValue("vol$r", $s ? $s['vol'] : '');
}

$tpl->saveAs('debug_output2.docx');
echo "SAVED -> debug_output2.docx";