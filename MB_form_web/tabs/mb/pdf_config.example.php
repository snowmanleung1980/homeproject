<?php
/**
 * Copy to pdf_config.local.php (not committed) and set the soffice path for NAS.
 *
 * Recommended on Synology DS423 (Web Station user `http` cannot use docker.sock):
 *  1) Container Manager project at /volume1/docker/mb-libreoffice
 *     → Gotenberg (LibreOffice) on 127.0.0.1:3100
 *  2) tabs/mb/bin/soffice.sh wrapper (Gotenberg HTTP; docker-run fallback)
 *  3) pdf_config.local.php pointing at that wrapper
 *
 * PHP disable_functions must not block proc_open. See docs/nas-libreoffice-install.md.
 */
return [
    // 'soffice' => __DIR__ . '/bin/soffice.sh',
    // 'gotenberg_url' => 'http://127.0.0.1:3100',
    'timeout' => 180,
    // 'disable_word' => true,  // force soffice-only on mixed hosts
];