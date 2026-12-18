<?php
/**
 * Delivery Order contacts JSON CRUD.
 * GET  ?action=list
 * POST JSON {action: create_company|update_company|delete_company|create_contact|update_contact|delete_contact, ...}
 */
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

require_once __DIR__ . '/lib_paths.php';

function fail($msg, $code = 400) {
    http_response_code($code);
    echo json_encode(['ok' => false, 'error' => $msg], JSON_UNESCAPED_UNICODE);
    exit;
}

function ok($data = []) {
    echo json_encode(array_merge(['ok' => true], $data), JSON_UNESCAPED_UNICODE);
    exit;
}

function load_contacts() {
    $default = ['companies' => [], 'updated_at' => null];
    return delivery_json_read(delivery_contacts_path(), $default);
}

function save_contacts($data) {
    $data['updated_at'] = (new DateTime('now', new DateTimeZone('Asia/Hong_Kong')))->format('c');
    if (!delivery_json_write(delivery_contacts_path(), $data)) {
        fail('Failed to write contacts JSON.', 500);
    }
}

function find_company(&$data, $id) {
    foreach ($data['companies'] as $i => $co) {
        if (($co['id'] ?? '') === $id) return $i;
    }
    return null;
}

$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
$action = $_GET['action'] ?? '';

if ($method === 'GET') {
    if ($action === '' || $action === 'list') {
        $data = load_contacts();
        ok(['companies' => $data['companies'] ?? [], 'updated_at' => $data['updated_at'] ?? null]);
    }
    fail('Unknown action.');
}

if ($method !== 'POST') {
    fail('GET or POST only.', 405);
}

$raw = file_get_contents('php://input');
$body = json_decode($raw ?: '', true);
if (!is_array($body)) {
    // also accept form-encoded
    $body = $_POST;
}
$action = $body['action'] ?? $action;
if ($action === '') fail('Missing action.');

$data = load_contacts();
if (!isset($data['companies']) || !is_array($data['companies'])) {
    $data['companies'] = [];
}

switch ($action) {
    case 'create_company': {
        $name = trim((string) ($body['name'] ?? ''));
        if ($name === '') fail('Company name required.');
        $co = [
            'id' => delivery_uuid(),
            'name' => $name,
            'chi_address' => trim((string) ($body['chi_address'] ?? '')),
            'eng_address' => trim((string) ($body['eng_address'] ?? '')),
            'remarks' => trim((string) ($body['remarks'] ?? '')),
            'contacts' => [],
        ];
        // optional first contact
        $cname = trim((string) ($body['contact_name'] ?? ''));
        $ctel = trim((string) ($body['contact_tel'] ?? ''));
        if ($cname !== '' || $ctel !== '') {
            $co['contacts'][] = [
                'id' => delivery_uuid(),
                'name' => $cname,
                'tel' => $ctel,
                'is_default' => true,
            ];
        }
        $data['companies'][] = $co;
        save_contacts($data);
        ok(['company' => $co]);
    }

    case 'update_company': {
        $id = (string) ($body['id'] ?? '');
        $i = find_company($data, $id);
        if ($i === null) fail('Company not found.', 404);
        foreach (['name', 'chi_address', 'eng_address', 'remarks'] as $f) {
            if (array_key_exists($f, $body)) {
                $data['companies'][$i][$f] = trim((string) $body[$f]);
            }
        }
        if (trim((string) $data['companies'][$i]['name']) === '') fail('Company name required.');
        save_contacts($data);
        ok(['company' => $data['companies'][$i]]);
    }

    case 'delete_company': {
        $id = (string) ($body['id'] ?? '');
        $i = find_company($data, $id);
        if ($i === null) fail('Company not found.', 404);
        array_splice($data['companies'], $i, 1);
        save_contacts($data);
        ok();
    }

    case 'create_contact': {
        $cid = (string) ($body['company_id'] ?? '');
        $i = find_company($data, $cid);
        if ($i === null) fail('Company not found.', 404);
        $name = trim((string) ($body['name'] ?? ''));
        $tel = trim((string) ($body['tel'] ?? ''));
        if ($name === '' && $tel === '') fail('Contact name or tel required.');
        if (!isset($data['companies'][$i]['contacts']) || !is_array($data['companies'][$i]['contacts'])) {
            $data['companies'][$i]['contacts'] = [];
        }
        $isDefault = !empty($body['is_default']) || count($data['companies'][$i]['contacts']) === 0;
        if ($isDefault) {
            foreach ($data['companies'][$i]['contacts'] as &$c) {
                $c['is_default'] = false;
            }
            unset($c);
        }
        $ct = [
            'id' => delivery_uuid(),
            'name' => $name,
            'tel' => $tel,
            'is_default' => $isDefault,
        ];
        $data['companies'][$i]['contacts'][] = $ct;
        save_contacts($data);
        ok(['contact' => $ct, 'company' => $data['companies'][$i]]);
    }

    case 'update_contact': {
        $cid = (string) ($body['company_id'] ?? '');
        $id = (string) ($body['id'] ?? '');
        $i = find_company($data, $cid);
        if ($i === null) fail('Company not found.', 404);
        $found = null;
        foreach ($data['companies'][$i]['contacts'] as $j => $c) {
            if (($c['id'] ?? '') === $id) { $found = $j; break; }
        }
        if ($found === null) fail('Contact not found.', 404);
        if (array_key_exists('name', $body)) $data['companies'][$i]['contacts'][$found]['name'] = trim((string) $body['name']);
        if (array_key_exists('tel', $body)) $data['companies'][$i]['contacts'][$found]['tel'] = trim((string) $body['tel']);
        if (!empty($body['is_default'])) {
            foreach ($data['companies'][$i]['contacts'] as $j => &$c) {
                $c['is_default'] = ($j === $found);
            }
            unset($c);
        }
        save_contacts($data);
        ok(['contact' => $data['companies'][$i]['contacts'][$found], 'company' => $data['companies'][$i]]);
    }

    case 'delete_contact': {
        $cid = (string) ($body['company_id'] ?? '');
        $id = (string) ($body['id'] ?? '');
        $i = find_company($data, $cid);
        if ($i === null) fail('Company not found.', 404);
        $found = null;
        foreach ($data['companies'][$i]['contacts'] as $j => $c) {
            if (($c['id'] ?? '') === $id) { $found = $j; break; }
        }
        if ($found === null) fail('Contact not found.', 404);
        array_splice($data['companies'][$i]['contacts'], $found, 1);
        // ensure one default if any remain
        $list = &$data['companies'][$i]['contacts'];
        if ($list) {
            $has = false;
            foreach ($list as $c) if (!empty($c['is_default'])) { $has = true; break; }
            if (!$has) $list[0]['is_default'] = true;
        }
        save_contacts($data);
        ok(['company' => $data['companies'][$i]]);
    }

    default:
        fail('Unknown action.');
}
