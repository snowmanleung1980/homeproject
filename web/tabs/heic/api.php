<?php
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$temp_dir = __DIR__ . '/temp/';
if (!is_dir($temp_dir)) mkdir($temp_dir, 0777, true);

// 1. 自動清理快取機制 - 刪除超過 1 小時的舊 ZIP 檔
$old_files = glob($temp_dir . '*.zip');
$now = time();
foreach ($old_files as $file) {
    if (is_file($file) && ($now - filemtime($file) >= 3600)) {
        unlink($file);
    }
}

// 2. 處理下載請求
if (isset($_GET['download'])) {
    $file = basename($_GET['download']);
    $path = $temp_dir . $file;
    if (file_exists($path)) {
        header('Content-Type: application/zip');
        header('Content-Disposition: attachment; filename="' . $file . '"');
        header('Content-Length: ' . filesize($path));
        readfile($path);
        exit;
    }
}

// 3. 接收轉換請求
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    echo json_encode(['error' => 'Invalid request method']);
    exit;
}

if (empty($_FILES['files']['name'][0])) {
    echo json_encode(['error' => 'No files uploaded']);
    exit;
}

$format = $_POST['format'] ?? 'jpg';
if (!in_array($format, ['jpg', 'png', 'webp'])) $format = 'jpg';

$max_dim = isset($_POST['max_dim']) ? intval($_POST['max_dim']) : 0;

$zip_filename = 'processed_images_' . date('Ymd_His') . '.zip';
$zip_filepath = $temp_dir . $zip_filename;

$zip = new ZipArchive();
if ($zip->open($zip_filepath, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== TRUE) {
    echo json_encode(['error' => 'Cannot create zip file']);
    exit;
}

$success_count = 0;
$files = $_FILES['files'];
$file_count = count($files['name']);

if (!extension_loaded('imagick')) {
    echo json_encode(['error' => '未啟用 Imagick 擴充。']);
    exit;
}

for ($i = 0; $i < $file_count; $i++) {
    $tmp_name = $files['tmp_name'][$i];
    $name = $files['name'][$i];
    
    if ($files['error'][$i] === UPLOAD_ERR_OK) {
        try {
            $im = new Imagick();
            $im->readImage($tmp_name);
            
            // 如果設定了最大邊長，進行等比例縮放 (true 表示 bestfit)
            if ($max_dim > 0) {
                $im->thumbnailImage($max_dim, $max_dim, true);
            }
            
            $im->setImageFormat($format);
            
            // 替換任意原副檔名為新格式
            $new_name = preg_replace('/\.[^.]+$/', '.' . $format, $name);
            
            // 寫入 ZIP
            $zip->addFromString($new_name, $im->getImageBlob());
            
            $im->clear();
            $im->destroy();
            $success_count++;
            
            @unlink($tmp_name);
        } catch (Exception $e) {
            continue;
        }
    }
}

$zip->close();

if ($success_count === 0) {
    @unlink($zip_filepath);
    echo json_encode(['error' => '所有檔案處理失敗。']);
    exit;
}

echo json_encode([
    'count' => $success_count,
    'download_url' => 'api.php?download=' . $zip_filename
]);