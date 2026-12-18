<?php
error_reporting(E_ALL);
ini_set('display_errors', 1);
header('Content-Type: text/plain; charset=utf-8');

require 'vendor/autoload.php';
use PhpOffice\PhpWord\TemplateProcessor;

$tpl = new TemplateProcessor('TBC_template.docx');
echo "PHPWord 見到嘅變數:\n";
print_r($tpl->getVariables());