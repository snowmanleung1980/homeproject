# Word COM docx → PDF helper for MB_form_web (Windows local / OpenAndRepair).
# Prefer LibreOffice soffice on Synology NAS; this is a Windows fallback only.
param(
    [Parameter(Mandatory = $true)][string]$DocxPath,
    [Parameter(Mandatory = $true)][string]$PdfPath
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $DocxPath)) {
    Write-Error "DOCX not found: $DocxPath"
    exit 2
}

$outDir = Split-Path -Parent $PdfPath
if ($outDir -and -not (Test-Path -LiteralPath $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}

$word = $null
$doc = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0

    # Documents.Open(..., OpenAndRepair=$true) — fillable F-* templates need repair open
    $doc = $word.Documents.Open(
        $DocxPath,
        $false,  # ConfirmConversions
        $true,   # ReadOnly
        $false,  # AddToRecentFiles
        "",      # PasswordDocument
        "",      # PasswordTemplate
        $true,   # Revert
        "",      # WritePasswordDocument
        "",      # WritePasswordTemplate
        0,       # Format
        "",      # Encoding
        $false,  # Visible
        $true    # OpenAndRepair
    )

    # 17 = wdExportFormatPDF
    $doc.ExportAsFixedFormat($PdfPath, 17)
    $doc.Close($false) | Out-Null
    $doc = $null

    if (-not (Test-Path -LiteralPath $PdfPath)) {
        Write-Error "PDF was not created."
        exit 3
    }
    Write-Output "OK"
    exit 0
}
catch {
    Write-Error $_.Exception.Message
    exit 1
}
finally {
    if ($null -ne $doc) {
        try { $doc.Close($false) | Out-Null } catch {}
    }
    if ($null -ne $word) {
        try { $word.Quit() | Out-Null } catch {}
        try {
            [System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($word) | Out-Null
        } catch {}
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
