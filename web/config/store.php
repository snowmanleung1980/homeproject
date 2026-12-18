<?php
define('DATA_FILE', __DIR__ . '/data.php');

function default_data() {
    return [
        'admin' => ['password_hash' => password_hash('admin1234', PASSWORD_DEFAULT)],
        'tabs'  => [],
    ];
}

function load_data() {
    if (!file_exists(DATA_FILE)) {
        $d = default_data();
        save_data($d);
        return $d;
    }
    $d = include DATA_FILE;
    return is_array($d) ? $d : default_data();
}

function save_data($data) {
    $php = "<?php\nreturn " . var_export($data, true) . ";\n";
    $fp = fopen(DATA_FILE, 'c+');
    if (!$fp) return false;
    flock($fp, LOCK_EX);
    ftruncate($fp, 0); rewind($fp);
    fwrite($fp, $php); fflush($fp);
    flock($fp, LOCK_UN); fclose($fp);
    return true;
}