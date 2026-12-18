<?php
/**
 * Fill Delivery Order Excel template (A4 two-up) without Composer.
 * Writes resolved values into both form halves; refreshes address sheet from JSON.
 */

require_once __DIR__ . '/lib_paths.php';

class DeliveryXlsxFill {
    private $ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main';
    private $shared = [];
    private $sharedIndex = [];

    /** @var array cellRef => ['type'=>'s'|'n'|'inline', 'value'=>mixed] */
    private $writes = [];

    /** Half field map: logical => cell refs for order 1 / order 2 */
    public static function halfMap($which) {
        // which: 1 (top) or 2 (bottom)
        if ((int) $which === 2) {
            return [
                'send_check'   => 'B18',
                'pickup_check' => 'E18',
                'request_by'   => 'C22',
                'request_date' => 'E22',
                'delivery_date'=> 'D24',
                'company'      => 'D25',
                'address'      => 'D26',
                'contact'      => 'C27',
                'tel'          => 'E27',
                'content'      => 'D28',
                'remarks'      => 'D29',
            ];
        }
        return [
            'send_check'   => 'B3',
            'pickup_check' => 'E3',
            'request_by'   => 'C7',
            'request_date' => 'E7',
            'delivery_date'=> 'D9',
            'company'      => 'D10',
            'address'      => 'D11',
            'contact'      => 'C12',
            'tel'          => 'E12',
            'content'      => 'D13',
            'remarks'      => 'D14',
        ];
    }

    /** YYYY-MM-DD → Excel serial (1900 date system) */
    public static function excelDate($ymd) {
        if (!$ymd || !preg_match('/^\d{4}-\d{2}-\d{2}$/', $ymd)) return null;
        $dt = DateTime::createFromFormat('Y-m-d', $ymd);
        if (!$dt) return null;
        $epoch = new DateTime('1899-12-30');
        return (int) $epoch->diff($dt)->format('%a');
    }

    public static function resolveAddress($company) {
        $chi = trim((string) ($company['chi_address'] ?? ''));
        $eng = trim((string) ($company['eng_address'] ?? ''));
        if ($chi !== '') return $chi;
        return $eng;
    }

    /**
     * @param array $order fields: type(send|pickup), request_by, request_date, delivery_date,
     *   company, address, contact, tel, content, remarks
     */
    public function applyHalf($which, array $order) {
        $m = self::halfMap($which);
        $type = strtolower((string) ($order['type'] ?? 'send'));
        $send = ($type === 'pickup') ? '☐' : '☑';
        $pick = ($type === 'pickup') ? '☑' : '☐';
        // allow explicit both/none via type=send|pickup only
        $this->setString($m['send_check'], $send);
        $this->setString($m['pickup_check'], $pick);

        $this->setString($m['request_by'], (string) ($order['request_by'] ?? ''));
        $rd = self::excelDate($order['request_date'] ?? '');
        if ($rd !== null) $this->setNumber($m['request_date'], $rd);
        else $this->setString($m['request_date'], (string) ($order['request_date'] ?? ''));

        $dd = self::excelDate($order['delivery_date'] ?? '');
        if ($dd !== null) $this->setNumber($m['delivery_date'], $dd);
        else $this->setString($m['delivery_date'], (string) ($order['delivery_date'] ?? ''));

        $this->setString($m['company'], (string) ($order['company'] ?? ''));
        $this->setString($m['address'], (string) ($order['address'] ?? ''));
        $this->setString($m['contact'], (string) ($order['contact'] ?? ''));
        $this->setString($m['tel'], (string) ($order['tel'] ?? ''));
        $this->setString($m['content'], (string) ($order['content'] ?? ''));
        $this->setString($m['remarks'], (string) ($order['remarks'] ?? ''));
    }

    public function clearHalf($which) {
        $m = self::halfMap($which);
        $this->setString($m['send_check'], '☐');
        $this->setString($m['pickup_check'], '☐');
        foreach (['request_by','request_date','delivery_date','company','address','contact','tel','content','remarks'] as $k) {
            $this->setString($m[$k], '');
        }
    }

    private function setString($ref, $text) {
        $this->writes[$ref] = ['type' => 's', 'value' => (string) $text];
    }

    private function setNumber($ref, $num) {
        $this->writes[$ref] = ['type' => 'n', 'value' => $num];
    }

    /**
     * Build filled xlsx from template. Optionally rewrite address sheet rows from $companies.
     * @return string path to temp xlsx
     */
    public function build($templatePath, $outPath, array $companies = null) {
        if (!is_file($templatePath)) {
            throw new RuntimeException('Template missing: ' . $templatePath);
        }
        if (!copy($templatePath, $outPath)) {
            throw new RuntimeException('Cannot copy template to work file.');
        }

        $zip = new ZipArchive();
        if ($zip->open($outPath) !== true) {
            throw new RuntimeException('Cannot open xlsx for fill.');
        }

        $this->loadShared($zip);
        $sheetPath = $this->sheetPathByName($zip, '工作表1');
        if (!$sheetPath) $sheetPath = 'xl/worksheets/sheet1.xml';

        $sheetXml = $zip->getFromName($sheetPath);
        if ($sheetXml === false) {
            $zip->close();
            throw new RuntimeException('Form sheet missing.');
        }

        $sheetXml = $this->applyWritesToSheet($sheetXml);
        $zip->addFromString($sheetPath, $sheetXml);

        if (is_array($companies)) {
            $addrPath = $this->sheetPathByName($zip, 'address');
            if ($addrPath) {
                $addrXml = $zip->getFromName($addrPath);
                if ($addrXml !== false) {
                    $zip->addFromString($addrPath, $this->rebuildAddressSheet($addrXml, $companies));
                }
            }
        }

        $this->saveShared($zip);
        $zip->close();
        return $outPath;
    }

    private function loadShared(ZipArchive $zip) {
        $this->shared = [];
        $this->sharedIndex = [];
        $xml = $zip->getFromName('xl/sharedStrings.xml');
        if ($xml === false) return;
        $dom = new DOMDocument();
        $dom->loadXML($xml);
        foreach ($dom->getElementsByTagNameNS($this->ns, 'si') as $si) {
            $text = '';
            foreach ($si->getElementsByTagNameNS($this->ns, 't') as $t) {
                $text .= $t->textContent;
            }
            $this->sharedIndex[$text] = count($this->shared);
            $this->shared[] = $text;
        }
    }

    private function sharedId($text) {
        if (isset($this->sharedIndex[$text])) {
            return $this->sharedIndex[$text];
        }
        $id = count($this->shared);
        $this->shared[] = $text;
        $this->sharedIndex[$text] = $id;
        return $id;
    }

    private function saveShared(ZipArchive $zip) {
        $ns = $this->ns;
        $parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'];
        $parts[] = '<sst xmlns="' . $ns . '" count="' . count($this->shared) . '" uniqueCount="' . count($this->shared) . '">';
        foreach ($this->shared as $s) {
            $parts[] = '<si><t>' . htmlspecialchars($s, ENT_XML1 | ENT_COMPAT, 'UTF-8') . '</t></si>';
        }
        $parts[] = '</sst>';
        $zip->addFromString('xl/sharedStrings.xml', implode('', $parts));
    }

    private function sheetPathByName(ZipArchive $zip, $name) {
        $wb = $zip->getFromName('xl/workbook.xml');
        $rels = $zip->getFromName('xl/_rels/workbook.xml.rels');
        if ($wb === false || $rels === false) return null;
        $relDom = new DOMDocument();
        $relDom->loadXML($rels);
        $ridmap = [];
        foreach ($relDom->getElementsByTagName('Relationship') as $rel) {
            $ridmap[$rel->getAttribute('Id')] = $rel->getAttribute('Target');
        }
        $wbDom = new DOMDocument();
        $wbDom->loadXML($wb);
        foreach ($wbDom->getElementsByTagNameNS($this->ns, 'sheet') as $sheet) {
            if ($sheet->getAttribute('name') === $name) {
                $rid = $sheet->getAttributeNS(
                    'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
                    'id'
                );
                $target = $ridmap[$rid] ?? '';
                if ($target === '') return null;
                return 'xl/' . ltrim($target, '/');
            }
        }
        return null;
    }

    private function applyWritesToSheet($xml) {
        $dom = new DOMDocument();
        $dom->preserveWhiteSpace = false;
        $dom->formatOutput = false;
        $dom->loadXML($xml);
        $xpath = new DOMXPath($dom);
        $xpath->registerNamespace('m', $this->ns);

        $sheetData = $xpath->query('//m:sheetData')->item(0);
        if (!$sheetData) {
            throw new RuntimeException('sheetData missing');
        }

        foreach ($this->writes as $ref => $info) {
            if (!preg_match('/^([A-Z]+)(\d+)$/', $ref, $m)) continue;
            $col = $m[1];
            $rowNum = (int) $m[2];

            $row = null;
            foreach ($xpath->query('./m:row[@r="' . $rowNum . '"]', $sheetData) as $rNode) {
                $row = $rNode;
                break;
            }
            if (!$row) {
                $row = $dom->createElementNS($this->ns, 'row');
                $row->setAttribute('r', (string) $rowNum);
                $this->insertRowSorted($sheetData, $row, $rowNum);
            }

            $cell = null;
            foreach ($xpath->query('./m:c[@r="' . $ref . '"]', $row) as $cNode) {
                $cell = $cNode;
                break;
            }
            if (!$cell) {
                $cell = $dom->createElementNS($this->ns, 'c');
                $cell->setAttribute('r', $ref);
                $this->insertCellSorted($row, $cell, $col);
            }

            // drop formula children
            while ($cell->firstChild) {
                $cell->removeChild($cell->firstChild);
            }
            // keep style if present
            if ($info['type'] === 's') {
                $idx = $this->sharedId($info['value']);
                $cell->setAttribute('t', 's');
                $v = $dom->createElementNS($this->ns, 'v', (string) $idx);
                $cell->appendChild($v);
            } else {
                if ($cell->hasAttribute('t')) $cell->removeAttribute('t');
                $v = $dom->createElementNS($this->ns, 'v', (string) $info['value']);
                $cell->appendChild($v);
            }
        }

        return $dom->saveXML();
    }

    private function insertRowSorted(DOMElement $sheetData, DOMElement $row, $rowNum) {
        $ns = $this->ns;
        $next = null;
        foreach ($sheetData->childNodes as $child) {
            if ($child->nodeType !== XML_ELEMENT_NODE) continue;
            if ($child->localName !== 'row') continue;
            $r = (int) $child->getAttribute('r');
            if ($r > $rowNum) {
                $next = $child;
                break;
            }
        }
        if ($next) $sheetData->insertBefore($row, $next);
        else $sheetData->appendChild($row);
    }

    private function insertCellSorted(DOMElement $row, DOMElement $cell, $col) {
        $next = null;
        foreach ($row->childNodes as $child) {
            if ($child->nodeType !== XML_ELEMENT_NODE) continue;
            if ($child->localName !== 'c') continue;
            $ref = $child->getAttribute('r');
            if (preg_match('/^([A-Z]+)/', $ref, $m)) {
                if ($this->colIndex($m[1]) > $this->colIndex($col)) {
                    $next = $child;
                    break;
                }
            }
        }
        if ($next) $row->insertBefore($cell, $next);
        else $row->appendChild($cell);
    }

    private function colIndex($col) {
        $n = 0;
        $len = strlen($col);
        for ($i = 0; $i < $len; $i++) {
            $n = $n * 26 + (ord($col[$i]) - 64);
        }
        return $n;
    }

    /**
     * Replace address sheet data rows (keep header + styles lightly).
     * Flattens companies → one row per contact (or one row if no contacts).
     */
    private function rebuildAddressSheet($xml, array $companies) {
        $dom = new DOMDocument();
        $dom->loadXML($xml);
        $xpath = new DOMXPath($dom);
        $xpath->registerNamespace('m', $this->ns);
        $sheetData = $xpath->query('//m:sheetData')->item(0);
        if (!$sheetData) return $xml;

        // keep header row 1 if present; remove other rows
        $header = null;
        foreach (iterator_to_array($sheetData->childNodes) as $child) {
            if ($child->nodeType !== XML_ELEMENT_NODE || $child->localName !== 'row') continue;
            if ($child->getAttribute('r') === '1') {
                $header = $child->cloneNode(true);
            }
            $sheetData->removeChild($child);
        }
        if ($header) {
            $sheetData->appendChild($header);
        } else {
            $header = $dom->createElementNS($this->ns, 'row');
            $header->setAttribute('r', '1');
            foreach ([['A1','Company'],['B1','Contact'],['C1','Tel'],['D1','ChiAddress'],['E1','EngAddress'],['F1','Remarks']] as $pair) {
                $c = $dom->createElementNS($this->ns, 'c');
                $c->setAttribute('r', $pair[0]);
                $c->setAttribute('t', 's');
                $v = $dom->createElementNS($this->ns, 'v', (string) $this->sharedId($pair[1]));
                $c->appendChild($v);
                $header->appendChild($c);
            }
            $sheetData->appendChild($header);
        }

        $r = 2;
        foreach ($companies as $co) {
            $contacts = $co['contacts'] ?? [];
            if (!$contacts) {
                $contacts = [['name' => '', 'tel' => '']];
            }
            foreach ($contacts as $ct) {
                $row = $dom->createElementNS($this->ns, 'row');
                $row->setAttribute('r', (string) $r);
                $vals = [
                    'A' => (string) ($co['name'] ?? ''),
                    'B' => (string) ($ct['name'] ?? ''),
                    'C' => (string) ($ct['tel'] ?? ''),
                    'D' => (string) ($co['chi_address'] ?? ''),
                    'E' => (string) ($co['eng_address'] ?? ''),
                    'F' => (string) ($co['remarks'] ?? ''),
                ];
                foreach ($vals as $col => $text) {
                    if ($text === '') continue;
                    $c = $dom->createElementNS($this->ns, 'c');
                    $c->setAttribute('r', $col . $r);
                    $c->setAttribute('t', 's');
                    $v = $dom->createElementNS($this->ns, 'v', (string) $this->sharedId($text));
                    $c->appendChild($v);
                    $row->appendChild($c);
                }
                $sheetData->appendChild($row);
                $r++;
            }
        }

        // update dimension
        $dim = $xpath->query('//m:dimension')->item(0);
        if ($dim) {
            $dim->setAttribute('ref', 'A1:F' . max(1, $r - 1));
        }

        // strip table auto-filter refs that may break — leave as-is if present
        return $dom->saveXML();
    }
}

/**
 * Convert xlsx → PDF via Gotenberg LibreOffice on NAS loopback.
 */
function delivery_xlsx_to_pdf($xlsxPath, $outdir) {
    $url = getenv('MB_PDF_GOTENBERG_URL');
    if (!is_string($url) || trim($url) === '') {
        // reuse MB local config if present
        $local = dirname(__DIR__) . '/mb/pdf_config.local.php';
        if (is_file($local)) {
            $cfg = include $local;
            if (is_array($cfg) && !empty($cfg['gotenberg_url'])) {
                $url = $cfg['gotenberg_url'];
            }
        }
    }
    if (!is_string($url) || trim($url) === '') {
        $url = 'http://127.0.0.1:3100';
    }
    $url = rtrim($url, '/') . '/forms/libreoffice/convert';

    if (!function_exists('curl_init')) {
        throw new RuntimeException('curl extension required for PDF conversion.');
    }

    $base = pathinfo($xlsxPath, PATHINFO_FILENAME);
    $outPdf = rtrim($outdir, DIRECTORY_SEPARATOR) . DIRECTORY_SEPARATOR . $base . '.pdf';

    $ch = curl_init($url);
    $cfile = new CURLFile(
        $xlsxPath,
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        basename($xlsxPath)
    );
    curl_setopt_array($ch, [
        CURLOPT_POST => true,
        CURLOPT_POSTFIELDS => ['files' => $cfile],
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HTTPHEADER => ['Gotenberg-Output-Filename: ' . $base],
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => 180,
    ]);
    $body = curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err = curl_error($ch);
    curl_close($ch);

    if ($body === false || $code < 200 || $code >= 300) {
        throw new RuntimeException('Gotenberg PDF failed (HTTP ' . $code . '): ' . $err);
    }
    if (substr($body, 0, 4) !== '%PDF') {
        throw new RuntimeException('Gotenberg response is not a PDF.');
    }
    if (file_put_contents($outPdf, $body) === false) {
        throw new RuntimeException('Cannot write PDF.');
    }
    return $outPdf;
}
