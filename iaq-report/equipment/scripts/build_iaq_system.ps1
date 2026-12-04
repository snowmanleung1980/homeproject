$ErrorActionPreference = "Stop"
# Rebuild IAQ system.xlsm from a clean ENV backup, import VBA from vba\,
# run UI_SetupAll (4 sheets + _SYS_STATE), strip printerSettings.
# Also refreshes ENV Equipment List.xlsm as colleague manual track only.

$eq = "C:\Users\Snowman\Documents\Project\iaq-report\equipment"
$scripts = Join-Path $eq "scripts"
$vbaDir = Join-Path $eq "vba"
$archive = Join-Path $eq "_archive"
$workDir = "C:\Temp\iaq-build"
New-Item -ItemType Directory -Force -Path $workDir | Out-Null

$clean = Get-ChildItem -LiteralPath $eq -Filter "ENV Equipment List_backup_before_iaq_*.xlsm" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $clean) {
  $clean = Get-ChildItem -LiteralPath $archive -Recurse -Filter "ENV Equipment List_backup_before_iaq_*.xlsm" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
if (-not $clean) {
  $clean = Get-ChildItem -LiteralPath $archive -Recurse -Filter "ENV Equipment List_backup_before_system_*.xlsm" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
if (-not $clean) { throw "No clean ENV Equipment List backup found under equipment or _archive." }

$modulesAll = @("edb.bas","edb_ui.bas","pdb.bas","pdb_ui.bas","rdb.bas","rdb_ui.bas") | ForEach-Object { Join-Path $vbaDir $_ }
$modulesManual = @("edb.bas","edb_ui.bas") | ForEach-Object { Join-Path $vbaDir $_ }
foreach ($m in $modulesAll) { if (-not (Test-Path -LiteralPath $m)) { throw "missing $m" } }

# Ensure CRLF in .bas (Excel VBA import)
foreach ($m in $modulesAll) {
  $raw = [IO.File]::ReadAllText($m)
  $norm = $raw -replace "`r`n", "`n" -replace "`n", "`r`n"
  if ($norm -ne $raw) { [IO.File]::WriteAllText($m, $norm) }
}

$systemWork = Join-Path $workDir "IAQ_system_build.xlsm"
$systemFinal = Join-Path $eq "IAQ system.xlsm"
$envPath = Join-Path $eq "ENV Equipment List.xlsm"
$envWork = Join-Path $workDir "ENV_manual_build.xlsm"
$stripPy = Join-Path $workDir "strip_printers_inplace.py"

$legacySheets = @(
  "Equip_List","Suspended","OWC_equip","WS","Calduedate",
  "Code List","Fixed Asset List","AAR","AAJ",
  "Editor","Calibration","Due_List",
  "Project_Home","Project_Editor","Project_Search",
  "RAW_Home","RAW_Editor","RAW_Search"
)
$keepSheets = @("Home","Equipment","Projects","RAW","_SYS_STATE")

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

  # Inject ThisWorkbook selection handler for master-detail click-load
  $tw = $wb.VBProject.VBComponents.Item("ThisWorkbook").CodeModule
  $marker = "UI_SheetSelectionChange"
  $existing = $tw.CountOfLines
  $hasHandler = $false
  if ($existing -gt 0) {
    $text = $tw.Lines(1, $existing)
    if ($text -match $marker) { $hasHandler = $true }
  }
  if (-not $hasHandler) {
    $handler = @"
Private Sub Workbook_SheetSelectionChange(ByVal Sh As Object, ByVal Target As Range)
    On Error Resume Next
    UI_SheetSelectionChange Sh, Target
    ProjectUI_SheetSelectionChange Sh, Target
    RawUI_SheetSelectionChange Sh, Target
    On Error GoTo 0
End Sub
"@
    $tw.AddFromString($handler)
    Write-Output "THISWORKBOOK_HANDLER_OK"
  }

  $excel.Run("UI_SetupAll", $true)
  Write-Output "UI_SetupAll_OK"

  $wb.Worksheets.Item("Home").Activate()
  foreach ($name in $legacySheets) {
    try {
      $excel.DisplayAlerts = $false
      $wb.Worksheets.Item($name).Delete()
      Write-Output "DEL_LEGACY $name"
    } catch {
      Write-Output "SKIP_LEGACY $name"
    }
  }

  # Ensure _SYS_STATE is VeryHidden
  try {
    $wb.Worksheets.Item("_SYS_STATE").Visible = 2
  } catch {}

  $names = @($wb.Worksheets | ForEach-Object { $_.Name })
  Write-Output ("SHEETS " + ($names -join ","))
  foreach ($need in @("Home","Equipment","Projects","RAW")) {
    if ($names -notcontains $need) { throw "Missing required UI sheet after cleanup: $need" }
  }

  $wb.Save()
  $wb.Close($true)
  $wb = $null
  Copy-Item -LiteralPath $systemWork -Destination $systemFinal -Force
  Write-Output "SAVED_SYSTEM $systemFinal"

  @'
from __future__ import annotations
import re, shutil, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

path = Path(r"C:\Users\Snowman\Documents\Project\iaq-report\equipment\IAQ system.xlsm")
tmp = Path(r"C:\Temp\iaq-build\IAQ_system_stripped.xlsm")
ET.register_namespace("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
ET.register_namespace("", "http://schemas.openxmlformats.org/spreadsheetml/2006/main")
if tmp.exists():
    tmp.unlink()
with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
    printer_files = {n for n in zin.namelist() if n.startswith("xl/printerSettings/")}
    print("drop", len(printer_files), "printer files")
    for name in zin.namelist():
        if name in printer_files:
            continue
        data = zin.read(name)
        if name.startswith("xl/worksheets/_rels/") and name.endswith(".rels"):
            root = ET.fromstring(data)
            removed = False
            for rel in list(root):
                if "printerSettings" in rel.attrib.get("Target", ""):
                    root.remove(rel)
                    removed = True
            if removed:
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        elif name.startswith("xl/worksheets/") and name.endswith(".xml") and "/_rels/" not in name:
            text = data.decode("utf-8")
            if 'r:id="' in text and "<pageSetup" in text:
                text2 = re.sub(r'(<pageSetup\b[^>]*?)\s+r:id="[^"]+"', r"\1", text)
                data = text2.encode("utf-8")
        elif name == "[Content_Types].xml":
            root = ET.fromstring(data)
            changed = False
            for el in list(root):
                if "printerSettings" in el.attrib.get("PartName", ""):
                    root.remove(el)
                    changed = True
            if changed:
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                s = data.decode("utf-8")
                if "xmlns=" not in s:
                    s = s.replace(
                        "<Types ",
                        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types" ',
                        1,
                    )
                    data = s.encode("utf-8")
        zout.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
shutil.copy2(tmp, path)
print("stripped", path)
with zipfile.ZipFile(path) as z:
    print("printer left", [n for n in z.namelist() if "printerSettings" in n])
'@ | Set-Content -LiteralPath $stripPy -Encoding UTF8
  python $stripPy
  Write-Output "STRIP_OK"

  if (Test-Path -LiteralPath $envPath) {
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
    foreach ($name in @("Equipment","Projects","RAW","_SYS_STATE","Project_Home","Project_Editor","Project_Search","RAW_Home","RAW_Editor","RAW_Search","Editor","Calibration","Due_List")) {
      try { $excel.DisplayAlerts = $false; $wb.Worksheets.Item($name).Delete(); Write-Output "DEL $name" } catch {}
    }
    $excel.Run("ColleagueEquipment_Setup", $true)
    Write-Output "ColleagueEquipment_Setup_OK"
    $wb.Save()
    $wb.Close($true)
    $wb = $null
    Copy-Item -LiteralPath $envWork -Destination $envPath -Force
    Write-Output "SAVED_ENV $envPath"
  } else {
    Write-Output "SKIP_ENV (missing $envPath)"
  }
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
