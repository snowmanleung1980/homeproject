<?php
error_reporting(E_ALL);
ini_set('display_errors', 1);

echo "ZipArchive exists: " . (class_exists('ZipArchive') ? 'YES ✅' : 'NO ❌') . "<br>";
echo "GD exists: " . (function_exists('imagecreate') ? 'YES ✅' : 'NO ❌') . "<br>";

require 'vendor/autoload.php';
try {
    $t = new \PhpOffice\PhpWord\TemplateProcessor('TBC_template.docx');
    echo "Template loaded OK ✅";
} catch (Throwable $e) {
    echo "ERROR: " . $e->getMessage();
}