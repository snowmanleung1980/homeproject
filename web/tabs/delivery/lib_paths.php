<?php
/**
 * Shared paths for Delivery Order tab.
 * Contacts/seq live under web/data; fillable template under tabs/delivery/templates.
 */
function delivery_web_root() {
    // tabs/delivery -> web
    return dirname(dirname(__DIR__));
}

function delivery_data_dir() {
    // Keep JSON next to the tab so Web Station (http) can write
    // (\\web\data is often not writable by the PHP user).
    $dir = __DIR__ . DIRECTORY_SEPARATOR . 'data';
    if (!is_dir($dir)) {
        @mkdir($dir, 0775, true);
    }
    return $dir;
}

function delivery_contacts_path() {
    return delivery_data_dir() . DIRECTORY_SEPARATOR . 'delivery_contacts.json';
}

function delivery_seq_path() {
    return delivery_data_dir() . DIRECTORY_SEPARATOR . 'delivery_seq.json';
}

function delivery_template_path() {
    $p = __DIR__ . DIRECTORY_SEPARATOR . 'templates' . DIRECTORY_SEPARATOR . 'Delivery-Order-fillable.xlsx';
    if (is_file($p)) return $p;
    $fallback = __DIR__ . DIRECTORY_SEPARATOR . 'Delivery Order-Template.xlsx';
    return $fallback;
}

function delivery_json_read($path, $default) {
    if (!is_file($path)) return $default;
    $raw = file_get_contents($path);
    if ($raw === false || $raw === '') return $default;
    $data = json_decode($raw, true);
    return is_array($data) ? $data : $default;
}

function delivery_json_write($path, $data) {
    $dir = dirname($path);
    if (!is_dir($dir)) {
        if (!@mkdir($dir, 0775, true)) {
            return false;
        }
    }
    $json = json_encode($data, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT);
    if ($json === false) return false;
    $tmp = $path . '.tmp.' . bin2hex(random_bytes(4));
    if (file_put_contents($tmp, $json . "\n") === false) return false;
    if (!@rename($tmp, $path)) {
        @unlink($path);
        if (!@rename($tmp, $path)) {
            @unlink($tmp);
            return false;
        }
    }
    return true;
}

function delivery_uuid() {
    $b = random_bytes(16);
    $b[6] = chr((ord($b[6]) & 0x0f) | 0x40);
    $b[8] = chr((ord($b[8]) & 0x3f) | 0x80);
    $h = bin2hex($b);
    return substr($h, 0, 8) . '-' . substr($h, 8, 4) . '-' . substr($h, 12, 4)
        . '-' . substr($h, 16, 4) . '-' . substr($h, 20, 12);
}

/**
 * Allocate next DO filename stem: Delivery Order-yyyymmdd-#
 * Uses Asia/Hong_Kong calendar date.
 */
function delivery_next_do_stem() {
    $tz = new DateTimeZone('Asia/Hong_Kong');
    $today = (new DateTime('now', $tz))->format('Ymd');
    $path = delivery_seq_path();
    $fp = fopen($path, 'c+');
    if (!$fp) {
        throw new RuntimeException('Cannot open sequence file.');
    }
    flock($fp, LOCK_EX);
    $raw = stream_get_contents($fp);
    $data = json_decode($raw ?: '', true);
    if (!is_array($data)) $data = ['date' => '', 'seq' => 0];
    if (($data['date'] ?? '') !== $today) {
        $data['date'] = $today;
        $data['seq'] = 0;
    }
    $data['seq'] = (int) $data['seq'] + 1;
    $stem = 'Delivery Order-' . $today . '-' . $data['seq'];
    ftruncate($fp, 0);
    rewind($fp);
    fwrite($fp, json_encode($data, JSON_PRETTY_PRINT) . "\n");
    fflush($fp);
    flock($fp, LOCK_UN);
    fclose($fp);
    return $stem;
}
