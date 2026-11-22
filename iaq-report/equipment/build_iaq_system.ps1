$ErrorActionPreference = "Stop"
# Rebuild IAQ system.xlsm (Snowman UI hub) from a clean equipment backup,
# then re-import VBA and run UI_SetupAll.
# Also refreshes ENV Equipment List.xlsm as colleague manual track only.
#
# Note: VBA source lines must stay under ~1023 characters or Excel Save fails.

$eq = "C:\Users\Snowman\Documents\Project\iaq-report\equipment"
$workDir = "C:\Temp\iaq-build"
New-Item -ItemType Directory -Force -Path $workDir | Out-Null

$clean = Get-ChildItem -LiteralPath $eq -Filter "ENV Equipment List_backup_before_iaq_*.xlsm" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $clean) {
  $clean = Get-ChildItem -LiteralPath $eq -Filter "ENV Equipment List_backup_before_system_*.xlsm" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
if (-not $clean) { throw "No clean ENV Equipment List backup found to clone from." }

$modulesAll = @("edb.bas","edb_ui.bas","pdb.bas","pdb_ui.bas","rdb.bas","rdb_ui.bas") | ForEach-Object { Join-Path $eq $_ }
$modulesManual = @("edb.bas","edb_ui.bas") | ForEach-Object { Join-Path $eq $_ }
foreach ($m in $modulesAll) { if (-not (Test-Path -LiteralPath $m)) { throw "missing $m" } }

$systemWork = Join-Path $workDir "IAQ_system_build.xlsm"
$systemFinal = Join-Path $eq "IAQ system.xlsm"
$envPath = Join-Path $eq "ENV Equipment List.xlsm"
$envWork = Join-Path $workDir "ENV_manual_build.xlsm"

Copy-Item -LiteralPath $clean.FullName -Destination $systemWork -Force
Write-Output "BASE $($clean.FullName)"

$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false
$excel.DisplayAlerts = $false
$excel.ScreenUpdating = $false
$excel.AutomationSecurity = 1
$wb = $null

try {
  $wb = $excel.Workbooks.Open($systemWork, 0, $false)
  $wanted = @("edb","edb_ui","pdb","pdb_ui","rdb","rdb_ui")
  $toRemove = @()
  foreach ($comp in @($wb.VBProject.VBComponents)) { if ($wanted -contains $comp.Name) { $toRemove += $comp } }
  foreach ($comp in $toRemove) { $wb.VBProject.VBComponents.Remove($comp) }
  foreach ($m in $modulesAll) {
    [void]$wb.VBProject.VBComponents.Import($m)
    Write-Output ("IMPORT_SYS " + [IO.Path]::GetFileName($m))
    $wb.Save()
  }
  $excel.Run("UI_SetupAll", $true)
  Write-Output "UI_SetupAll_OK"
  $wb.Save()
  $wb.Close($true)
  $wb = $null
  Copy-Item -LiteralPath $systemWork -Destination $systemFinal -Force
  Write-Output "SAVED_SYSTEM $systemFinal"

  Copy-Item -LiteralPath $envPath -Destination $envWork -Force
  $wb = $excel.Workbooks.Open($envWork, 0, $false)
  $kill = @("pdb","pdb_ui","rdb","rdb_ui","edb","edb_ui")
  $toRemove = @()
  foreach ($comp in @($wb.VBProject.VBComponents)) { if ($kill -contains $comp.Name) { $toRemove += $comp } }
  foreach ($comp in $toRemove) { $wb.VBProject.VBComponents.Remove($comp) }
  foreach ($m in $modulesManual) {
    [void]$wb.VBProject.VBComponents.Import($m)
    Write-Output ("IMPORT_ENV " + [IO.Path]::GetFileName($m))
    $wb.Save()
  }
  foreach ($name in @("Project_Home","Project_Editor","Project_Search","RAW_Home","RAW_Editor","RAW_Search")) {
    try { $excel.DisplayAlerts = $false; $wb.Worksheets.Item($name).Delete(); Write-Output "DEL $name" } catch {}
  }
  $excel.Run("ColleagueEquipment_Setup", $true)
  Write-Output "ColleagueEquipment_Setup_OK"
  $wb.Save()
  $wb.Close($true)
  $wb = $null
  Copy-Item -LiteralPath $envWork -Destination $envPath -Force
  Write-Output "SAVED_ENV $envPath"
  Write-Output "DONE"
}
catch {
  Write-Output ("ERROR: " + $_.Exception.Message)
  throw
}
finally {
  if ($wb -ne $null) { try { $wb.Close($false) } catch {} }
  try { $excel.Quit() } catch {}
  [System.Runtime.InteropServices.Marshal]::ReleaseComObject($excel) | Out-Null
  [GC]::Collect()
  [GC]::WaitForPendingFinalizers()
}
