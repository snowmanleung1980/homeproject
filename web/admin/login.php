<?php
require_once __DIR__ . '/../config/auth.php';
start_sess();
$err = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $data = load_data();
    if (password_verify($_POST['password'] ?? '', $data['admin']['password_hash'] ?? '')) {
        $_SESSION['is_admin'] = true; header('Location: index.php'); exit;
    } else $err = '密碼錯誤';
}
?>
<!doctype html><html lang="zh-HK"><head><meta charset="utf-8">
<title>管理員登入</title><link rel="stylesheet" href="../assets/style.css">
<style>body{display:flex;align-items:center;justify-content:center}</style></head>
<body><div class="modal-box"><h3>🔑 管理員登入</h3>
<form method="post">
<input type="password" name="password" placeholder="管理員密碼" autofocus>
<div class="err"><?= htmlspecialchars($err) ?></div>
<div class="modal-actions"><a class="btn" href="../index.php">返回</a>
<button id="pwOk">登入</button></div></form></div></body></html>