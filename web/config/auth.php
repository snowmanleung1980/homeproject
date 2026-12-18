<?php
require_once __DIR__ . '/store.php';

function start_sess() {
    if (session_status() !== PHP_SESSION_ACTIVE) {
        session_set_cookie_params([
            'httponly' => true, 'samesite' => 'Lax',
            'secure' => (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off'),
        ]);
        session_start();
    }
}
function is_admin()        { return !empty($_SESSION['is_admin']); }
function unlocked_tabs()   { return $_SESSION['unlocked'] ?? []; }

function can_access($tab) {
    if (is_admin()) return true;
    if (!empty($tab['public'])) return true;
    if (empty($tab['password_hash'])) return false;   // 已 void = 只有管理員
    return in_array($tab['id'], unlocked_tabs(), true);
}
function verify_tab_password($tab, $pw) {
    return !empty($tab['password_hash']) && password_verify($pw, $tab['password_hash']);
}