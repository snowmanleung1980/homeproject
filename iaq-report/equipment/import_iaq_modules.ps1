$ErrorActionPreference = "Stop"
$eq = "C:\Users\Snowman\Documents\Project\iaq-report\equipment"
$src = Join-Path $eq "ENV Equipment List.xlsm"
$bak = Join-Path $eq ("ENV Equipment List_backup_before_iaq_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".xlsm")
$modules = @(
  (Join-Path $eq "edb.bas"),
  (Join-Path $eq "edb_ui.bas"),
  (Join-Path $eq "pdb.bas"),
  (Join-Path $eq "pdb_ui.bas"),
  (Join-Path $eq "rdb.bas"),
  (Join-Path $eq "rdb_ui.bas")
)

if (-not (Test-Path -LiteralPath $src)) { throw "workbook missing: $src" }
foreach ($m in $modules) {
  if (-not (Test-Path -LiteralPath $m)) { throw "module missing: $m" }
}

Copy-Item -LiteralPath $src -Destination $bak -Force
Write-Output "BACKUP_OK $bak"

$excel = $null
$wb = $null
try {
  $excel = New-Object -ComObject Excel.Application
  $excel.Visible = $false
  $excel.DisplayAlerts = $false
  $excel.ScreenUpdating = $false
  $excel.AutomationSecurity = 1
  $wb = $excel.Workbooks.Open($src, 0, $false)

  $wanted = @("edb", "edb_ui", "pdb", "pdb_ui", "rdb", "rdb_ui")
  $toRemove = @()
  foreach ($comp in @($wb.VBProject.VBComponents)) {
    if ($wanted -contains $comp.Name) { $toRemove += $comp }
  }
  foreach ($comp in $toRemove) {
    Write-Output ("REMOVE " + $comp.Name)
    $wb.VBProject.VBComponents.Remove($comp)
  }

  foreach ($m in $modules) {
    [void]$wb.VBProject.VBComponents.Import($m)
    Write-Output ("IMPORT " + [IO.Path]::GetFileName($m))
  }

  $names = @()
  foreach ($comp in @($wb.VBProject.VBComponents)) { $names += $comp.Name }
  Write-Output ("MODULES=" + ($names -join ","))
  foreach ($n in $wanted) {
    if ($names -notcontains $n) { throw "module missing after import: $n" }
  }

  # Build UI sheets quietly.
  $excel.Run("UI_SetupAll", $true)
  Write-Output "UI_SetupAll_OK"

  $wb.Save()
  $wb.Close($true)
  $wb = $null
  Write-Output "SAVED"
} catch {
  Write-Output ("ERROR: " + $_.Exception.Message)
  if ($_.Exception.InnerException) {
    Write-Output ("INNER: " + $_.Exception.InnerException.Message)
  }
  throw
} finally {
  if ($wb -ne $null) { try { $wb.Close($false) } catch {} }
  if ($excel -ne $null) {
    try { $excel.Quit() } catch {}
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($excel) | Out-Null
  }
  [GC]::Collect()
  [GC]::WaitForPendingFinalizers()
}
