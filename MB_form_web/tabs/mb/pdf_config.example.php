<?php
/**
 * Copy to pdf_config.local.php (not committed) and set the soffice path for NAS.
 *
 * Synology options (pick one):
 *  1) Docker wrapper script at tabs/mb/bin/soffice.sh that runs:
 *       docker run --rm -v "$INDIR:/data" libreoffice/libreoffice \
 *         soffice --headless --convert-to pdf --outdir /data /data/file.docx
 *  2) Entware / manual LibreOffice install → absolute soffice path
 *  3) Bind-mount soffice from a Container Manager project
 *
 * PHP Web Station user must be allowed to exec the binary (disable_functions
 * must not block proc_open / exec).
 */
return [
    // 'soffice' => '/usr/bin/soffice',
    // 'soffice' => __DIR__ . '/bin/soffice.sh',
    'timeout' => 120,
    // 'disable_word' => true,  // force soffice-only on mixed hosts
];
