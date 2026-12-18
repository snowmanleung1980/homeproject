<?php
require_once __DIR__ . '/config/auth.php';
start_sess();
header('Content-Type: application/json');
$data = load_data();
if (($_POST['action'] ?? '') === 'unlock') {
    $id = $_POST['id'] ?? ''; $pw = $_POST['password'] ?? '';
    $tab = null;
    foreach ($data['tabs'] as $t) if ($t['id'] === $id) $tab = $t;
    if (!$tab) { echo json_encode(['ok'=>false,'msg'=>'找不到分頁']); exit; }
    if (verify_tab_password($tab, $pw)) {
        $_SESSION['unlocked'][] = $id;
        $_SESSION['unlocked'] = array_values(array_unique($_SESSION['unlocked']));
        echo json_encode(['ok'=>true]);
    } else echo json_encode(['ok'=>false,'msg'=>'密碼錯誤']);
    exit;
}
echo json_encode(['ok'=>false,'msg'=>'unknown']);