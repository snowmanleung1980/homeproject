<?php
const API = '/tabs/weather/weather_api.php';
/* /web/tabs/weather/weather_api.php
   Backend for the Weather Data tab. Talks to MariaDB, returns JSON.
   DB credentials live here ONLY (server-side) — never sent to the browser.
   Chinese station names come from the weather_station lookup table
   (English name is the key). weather_stations.json is a fallback only. */

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

/* ====== DB CONFIG — 填你自己的帳密 ====== */
$DB_HOST = '192.168.1.160';
$DB_PORT = 3306;
$DB_NAME = 'test';
$DB_USER = 'weather_ro';
$DB_PASS = '*6Rr5323273';
/* ======================================== */

/* dataset key -> table + which columns are "values" (used for empty-result headers) */
$TABLES = [
  'temperature' => ['table' => 'reg_temperature', 'value_cols' => ['air_temp']],
  'humidity'    => ['table' => 'reg_humidity',    'value_cols' => ['rh']],
  'pressure'    => ['table' => 'reg_pressure',    'value_cols' => ['mslp']],
  'wind'        => ['table' => 'reg_wind',         'value_cols' => ['wind_direction','wind_speed','max_gust']],
  'rainfall'    => ['table' => 'hourly_rainfall',  'value_cols' => ['station_id','rainfall_mm']],
];

function fail($msg, $code = 400) {
  http_response_code($code);
  echo json_encode(['error' => $msg], JSON_UNESCAPED_UNICODE);
  exit;
}

/* validate a YYYY-MM-DD string */
function valid_date($d) {
  return preg_match('/^\d{4}-\d{2}-\d{2}$/', (string)$d) === 1;
}

/* English station name -> ['station_zh'=>..., 'station_id'=>...] */
function station_lookup($pdo = null) {
  static $map = null;
  if ($map !== null) return $map;
  $map = [];
  if ($pdo) {
    try {
      $rows = $pdo->query("SELECT station, station_zh, station_id FROM `weather_station`")->fetchAll();
      foreach ($rows as $r) {
        if (!isset($r['station'])) continue;
        $map[$r['station']] = $r;
      }
    } catch (Exception $e) {
      $map = [];
    }
  }
  if ($map) return $map;
  $path = __DIR__ . '/weather_stations.json';
  if (!is_readable($path)) return $map;
  $rows = json_decode(file_get_contents($path), true);
  if (!is_array($rows)) return $map;
  foreach ($rows as $r) {
    if (!isset($r['station'])) continue;
    $map[$r['station']] = $r;
  }
  return $map;
}

function station_zh($en, $pdo = null) {
  $m = station_lookup($pdo);
  if (isset($m[$en]['station_zh']) && $m[$en]['station_zh'] !== '') {
    return $m[$en]['station_zh'];
  }
  return $en;
}

/* Insert station_zh immediately after station in columns and rows */
function with_station_zh($rows, $cols, $pdo = null) {
  $out_rows = [];
  foreach ($rows as $r) {
    $nr = [];
    $en = isset($r['station']) ? $r['station'] : '';
    $inserted = false;
    foreach ($r as $k => $v) {
      $nr[$k] = $v;
      if ($k === 'station') {
        $nr['station_zh'] = station_zh($en, $pdo);
        $inserted = true;
      }
    }
    if (!$inserted) $nr['station_zh'] = station_zh($en, $pdo);
    $out_rows[] = $nr;
  }
  $out_cols = [];
  $has = false;
  foreach ($cols as $c) {
    $out_cols[] = $c;
    if ($c === 'station') {
      $out_cols[] = 'station_zh';
      $has = true;
    }
  }
  if (!$has) $out_cols[] = 'station_zh';
  return [$out_rows, $out_cols];
}

$action  = $_GET['action']  ?? '';
$dataset = $_GET['dataset'] ?? '';

if (!isset($TABLES[$dataset])) fail('Unknown dataset');
$tbl = $TABLES[$dataset]['table'];

/* connect */
try {
  $dsn = "mysql:host=$DB_HOST;port=$DB_PORT;dbname=$DB_NAME;charset=utf8mb4";
  $pdo = new PDO($dsn, $DB_USER, $DB_PASS, [
    PDO::ATTR_ERRMODE            => PDO::ERRMODE_EXCEPTION,
    PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
  ]);
} catch (Exception $e) {
  fail('DB connect failed: ' . $e->getMessage(), 500);
}

station_lookup($pdo);

/* ---- action: stations (distinct stations for a dataset, with Chinese names) ---- */
if ($action === 'stations') {
  try {
    $names = $pdo->query("SELECT DISTINCT station FROM `$tbl` ORDER BY station")
                 ->fetchAll(PDO::FETCH_COLUMN);
    $stations = [];
    foreach ($names as $s) {
      $stations[] = ['station' => $s, 'station_zh' => station_zh($s, $pdo)];
    }
    usort($stations, function ($a, $b) {
      $c = strcoll($a['station_zh'], $b['station_zh']);
      return $c !== 0 ? $c : strcasecmp($a['station'], $b['station']);
    });
    echo json_encode(['stations' => $stations], JSON_UNESCAPED_UNICODE);
  } catch (Exception $e) {
    fail('Query failed: ' . $e->getMessage(), 500);
  }
  exit;
}

/* ---- action: query (filtered rows) ---- */
if ($action === 'query') {
  $start   = $_GET['start']   ?? '';
  $end     = $_GET['end']     ?? '';
  $station = $_GET['station'] ?? 'ALL';
  $limit   = intval($_GET['limit'] ?? 50000);
  if ($limit < 1)      $limit = 1;
  if ($limit > 200000) $limit = 200000;

  if (!valid_date($start) || !valid_date($end)) fail('Invalid date range');

  $sql    = "SELECT * FROM `$tbl` WHERE obs_time >= ? AND obs_time <= ?";
  $params = [$start . ' 00:00:00', $end . ' 23:59:59'];

  if ($station !== 'ALL' && $station !== '') {
    $sql     .= " AND station = ?";
    $params[] = $station;
  }
  $sql .= " ORDER BY obs_time, station LIMIT " . $limit;

  try {
    $stmt = $pdo->prepare($sql);
    $stmt->execute($params);
    $rows = $stmt->fetchAll();
  } catch (Exception $e) {
    fail('Query failed: ' . $e->getMessage(), 500);
  }

  /* stable column order even when no rows */
  $cols = $rows
    ? array_keys($rows[0])
    : array_merge(['obs_time', 'station'], $TABLES[$dataset]['value_cols']);

  list($rows, $cols) = with_station_zh($rows, $cols, $pdo);

  echo json_encode([
    'columns' => $cols,
    'rows'    => $rows,
    'count'   => count($rows),
    'capped'  => (count($rows) >= $limit),
  ], JSON_UNESCAPED_UNICODE);
  exit;
}

fail('Unknown action');
