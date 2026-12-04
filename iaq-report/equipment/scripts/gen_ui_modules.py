#!/usr/bin/env python3
"""Generate IAQ system 4-sheet VBA UI modules (CRLF, no line continuations)."""
from __future__ import annotations

from pathlib import Path

VBA = Path(__file__).resolve().parent.parent / "vba"


def w(path: Path, text: str) -> None:
    path.write_text(text.replace("\n", "\r\n"), encoding="utf-8", newline="")
    print("wrote", path.name, "lines", text.count("\n") + 1)


EDB_UI = r'''Attribute VB_Name = "edb_ui"
Option Explicit

'==========================================================
' IAQ system Equipment + Home UI (4-sheet layout)
' Sheets: Home, Equipment, (_SYS_STATE shared), Projects, RAW
' Windows x64 + Excel VBA7 64-bit ONLY
' No line-continuation characters are used.
'==========================================================

Private Const SH_HOME As String = "Home"
Private Const SH_EQUIP As String = "Equipment"
Private Const SH_SYS As String = "_SYS_STATE"
Private Const SH_ACTIVE As String = "Equip_List"
Private Const SH_SUSP As String = "Suspended"
Private Const LIST_HEADER As Long = 5
Private Const LIST_FIRST As Long = 6
Private Const DETAIL_COL As Long = 9
Private Const FORM_FIRST_ROW As Long = 8

Public Sub UI_Setup(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim sys As Worksheet
    Dim fields As Collection
    Dim field As Variant
    Dim i As Long
    Dim r As Long
    Dim half As Long
    Dim reqRow As Long
    Dim btnRow As Long
    Dim seq As Long
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set sys = GetSheet(SH_SYS)
    sys.Cells.Clear
    sys.Range("A1").Value2 = "IAQ system state (do not edit)"
    sys.Range("A1").Font.Bold = True
    sys.Range("A3").Value2 = "Selected equipment_no"
    DefineName "sys_selected_equipment", sys.Range("B3")
    sys.Range("A4").Value2 = "Selected project_key"
    DefineName "sys_selected_project", sys.Range("B4")
    sys.Range("A5").Value2 = "Selected raw_file_id"
    DefineName "sys_selected_raw", sys.Range("B5")
    sys.Range("A6").Value2 = "Show inactive"
    DefineName "sys_show_inactive", sys.Range("B6")
    sys.Range("B6").Value2 = "NO"
    sys.Range("A8").Value2 = "Equipment No list (dropdown cache)"
    DefineName "sys_equip_list", sys.Range("A9")
    sys.Range("C8").Value2 = "Serial list (ignore -)"
    DefineName "sys_serial_list", sys.Range("C9")
    sys.Range("E8").Value2 = "Project key list"
    DefineName "sys_project_list", sys.Range("E9")
    sys.Visible = xlSheetVeryHidden

    Set ws = GetSheet(SH_EQUIP)
    ws.Cells.Clear
    DeleteSheetButtons ws
    ApplySheetTheme ws

    ws.Range("A1").Value2 = "Equipment"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "Master list (left) + detail (right). Save writes IAQ.db only."

    ws.Range("A3").Value2 = "Search"
    DefineName "eq_search", ws.Range("B3")
    ws.Range("C3").Value2 = "Status"
    DefineName "eq_status_filter", ws.Range("D3")
    With ws.Range("D3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ACTIVE,ALL,SUSPENDED"
    End With
    ws.Range("D3").Value2 = "ACTIVE"
    ws.Range("E3").Value2 = "Due only"
    DefineName "eq_due_only", ws.Range("F3")
    With ws.Range("F3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="NO,YES"
    End With
    ws.Range("F3").Value2 = "NO"

    MakeButton ws, ws.Range("A4"), "Apply Filter", "UI_ApplyEquipmentFilter"
    MakeButton ws, ws.Range("C4"), "Reset", "UI_ResetEquipmentFilter"
    MakeButton ws, ws.Range("E4"), "+ New", "UI_NewEquipment"
    MakeButton ws, ws.Range("G4"), "Save Changes", "UI_SaveEquipment"
    MakeButton ws, ws.Range("I4"), "Load Selected", "UI_LoadSelectedEquipment"
    MakeButton ws, ws.Range("K4"), "Export List", "UI_ExportEquipmentList"
    MakeButton ws, ws.Range("M4"), "Home", "UI_OpenHome"

    ws.Cells(LIST_HEADER, 2).Value2 = "Equipment No."
    ws.Cells(LIST_HEADER, 3).Value2 = "Description"
    ws.Cells(LIST_HEADER, 4).Value2 = "Brand / Model"
    ws.Cells(LIST_HEADER, 5).Value2 = "Serial No."
    ws.Cells(LIST_HEADER, 6).Value2 = "Next Due"
    ws.Cells(LIST_HEADER, 7).Value2 = "Status"
    ws.Range(ws.Cells(LIST_HEADER, 2), ws.Cells(LIST_HEADER, 7)).Font.Bold = True

    ws.Cells(5, DETAIL_COL).Value2 = "Detail"
    ws.Cells(5, DETAIL_COL).Font.Bold = True
    ws.Cells(5, DETAIL_COL).Font.Size = 12
    DefineName "f_status_info", ws.Cells(5, DETAIL_COL + 2)
    ws.Cells(5, DETAIL_COL + 2).Value2 = "Select a row or enter Equipment No. then Load."

    ws.Cells(6, DETAIL_COL).Value2 = "Equipment No."
    ws.Cells(6, DETAIL_COL).Font.Bold = True
    DefineName "f_equipment_no", ws.Cells(6, DETAIL_COL + 1)
    With ws.Cells(6, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="=_SYS_STATE!$A$9:$A$500"
    End With
    ws.Cells(6, DETAIL_COL + 2).Value2 = "Record Status"
    DefineName "f_record_status", ws.Cells(6, DETAIL_COL + 3)
    With ws.Cells(6, DETAIL_COL + 3).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ACTIVE,SUSPENDED"
    End With
    ws.Cells(6, DETAIL_COL + 3).Value2 = "ACTIVE"
    DefineName "f_seed_badge", ws.Cells(7, DETAIL_COL + 1)
    ws.Cells(7, DETAIL_COL).Value2 = "Source"
    ws.Cells(7, DETAIL_COL + 1).Value2 = ""

    Set fields = FieldMappings()
    half = (fields.Count + 1) \ 2
    For i = 1 To fields.Count
        field = fields(i)
        If i <= half Then
            r = FORM_FIRST_ROW + i - 1
            ws.Cells(r, DETAIL_COL).Value2 = Split(CStr(field(1)), "|")(0)
            DefineName "f_" & CStr(field(0)), ws.Cells(r, DETAIL_COL + 1)
        Else
            r = FORM_FIRST_ROW + i - half - 1
            ws.Cells(r, DETAIL_COL + 2).Value2 = Split(CStr(field(1)), "|")(0)
            DefineName "f_" & CStr(field(0)), ws.Cells(r, DETAIL_COL + 3)
        End If
    Next i

    On Error Resume Next
    With FRange("f_calibration_method").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="Internal,External"
    End With
    With FRange("f_serial_number").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="=_SYS_STATE!$C$9:$C$500"
    End With
    On Error GoTo 0

    reqRow = FORM_FIRST_ROW + half + 2
    ws.Cells(reqRow - 1, DETAIL_COL).Value2 = "Calibration requirements"
    ws.Cells(reqRow - 1, DETAIL_COL).Font.Bold = True
    ws.Cells(reqRow, DETAIL_COL + 1).Value2 = "Requirement"
    ws.Cells(reqRow, DETAIL_COL + 2).Value2 = "Interval"
    ws.Cells(reqRow, DETAIL_COL + 3).Value2 = "Calibration By"
    ws.Range(ws.Cells(reqRow, DETAIL_COL + 1), ws.Cells(reqRow, DETAIL_COL + 3)).Font.Bold = True
    For seq = 1 To 3
        ws.Cells(reqRow + seq, DETAIL_COL).Value2 = "Requirement " & seq
        DefineName "f_req" & seq, ws.Cells(reqRow + seq, DETAIL_COL + 1)
        DefineName "f_int" & seq, ws.Cells(reqRow + seq, DETAIL_COL + 2)
        DefineName "f_by" & seq, ws.Cells(reqRow + seq, DETAIL_COL + 3)
    Next seq

    btnRow = reqRow + 5
    ws.Cells(btnRow, DETAIL_COL).Value2 = "Add calibration record"
    ws.Cells(btnRow, DETAIL_COL).Font.Bold = True
    ws.Cells(btnRow + 1, DETAIL_COL).Value2 = "Type"
    DefineName "c_type", ws.Cells(btnRow + 1, DETAIL_COL + 1)
    With ws.Cells(btnRow + 1, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="FULL,POINT CHECK"
    End With
    ws.Cells(btnRow + 1, DETAIL_COL + 1).Value2 = "FULL"
    ws.Cells(btnRow + 2, DETAIL_COL).Value2 = "Calibration date"
    DefineName "c_date", ws.Cells(btnRow + 2, DETAIL_COL + 1)
    ws.Cells(btnRow + 3, DETAIL_COL).Value2 = "Next due (blank=auto)"
    DefineName "c_next_due", ws.Cells(btnRow + 3, DETAIL_COL + 1)
    ws.Cells(btnRow + 4, DETAIL_COL).Value2 = "Calibrated by"
    DefineName "c_by", ws.Cells(btnRow + 4, DETAIL_COL + 1)
    ws.Cells(btnRow + 5, DETAIL_COL).Value2 = "Company"
    DefineName "c_company", ws.Cells(btnRow + 5, DETAIL_COL + 1)
    ws.Cells(btnRow + 6, DETAIL_COL).Value2 = "Certificate"
    DefineName "c_cert", ws.Cells(btnRow + 6, DETAIL_COL + 1)
    ws.Cells(btnRow + 7, DETAIL_COL).Value2 = "Result"
    DefineName "c_result", ws.Cells(btnRow + 7, DETAIL_COL + 1)
    ws.Cells(btnRow + 8, DETAIL_COL).Value2 = "Remark"
    DefineName "c_remark", ws.Cells(btnRow + 8, DETAIL_COL + 1)
    ws.Cells(btnRow + 9, DETAIL_COL).Value2 = "Update equipment dates"
    DefineName "c_update_equipment", ws.Cells(btnRow + 9, DETAIL_COL + 1)
    With ws.Cells(btnRow + 9, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="YES,NO"
    End With
    ws.Cells(btnRow + 9, DETAIL_COL + 1).Value2 = "YES"
    DefineName "c_equipment_no", ws.Cells(6, DETAIL_COL + 1)
    DefineName "c_status_info", ws.Cells(btnRow, DETAIL_COL + 2)

    MakeButton ws, ws.Cells(btnRow + 10, DETAIL_COL), "Save calibration", "UI_AddCalibration"
    MakeButton ws, ws.Cells(btnRow + 10, DETAIL_COL + 2), "Load history", "UI_LoadCalibration"
    MakeButton ws, ws.Cells(btnRow + 10, DETAIL_COL + 4), "Suspend / Reactivate", "UI_ToggleSuspend"
    MakeButton ws, ws.Cells(btnRow + 11, DETAIL_COL), "Clear form", "UI_ClearForm"

    ws.Cells(btnRow + 13, DETAIL_COL).Value2 = "Calibration history (newest first)"
    ws.Cells(btnRow + 13, DETAIL_COL).Font.Bold = True
    DefineName "eq_hist_anchor", ws.Cells(btnRow + 14, DETAIL_COL)

    ws.Columns("A").ColumnWidth = 12
    ws.Columns("B").ColumnWidth = 16
    ws.Columns("C").ColumnWidth = 28
    ws.Columns("D").ColumnWidth = 18
    ws.Columns("E").ColumnWidth = 14
    ws.Columns("F").ColumnWidth = 12
    ws.Columns("G").ColumnWidth = 12
    ws.Columns("I").ColumnWidth = 28
    ws.Columns("J").ColumnWidth = 28
    ws.Columns("K").ColumnWidth = 22
    ws.Columns("L").ColumnWidth = 28

    SetupHomeSheet

    DeleteObsoleteSheets

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    On Error Resume Next
    UI_RefreshDropdownCaches True
    UI_ApplyEquipmentFilter True
    UI_RefreshDashboard True
    On Error GoTo 0

    If Not quiet Then MsgBox "Equipment + Home sheets ready.", vbInformation, "UI Setup"

End Sub

Private Sub SetupHomeSheet()

    Dim ws As Worksheet

    Set ws = GetSheet(SH_HOME)
    ws.Cells.Clear
    DeleteSheetButtons ws
    ApplySheetTheme ws

    ws.Range("A1").Value2 = "IAQ system"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 18
    ws.Range("A2").Value2 = "SQLite database:"
    DefineName "s_db_path", ws.Range("B2")
    ws.Range("B2").Value2 = DatabasePath()
    ws.Range("D2").Value2 = "Status"
    DefineName "s_db_status", ws.Range("E2")
    ws.Range("E2").Value2 = "Ready"

    MakeButton ws, ws.Range("A3"), "Equipment", "UI_OpenEquipment"
    MakeButton ws, ws.Range("C3"), "Projects", "ProjectUI_OpenProjects"
    MakeButton ws, ws.Range("E3"), "RAW", "RawUI_OpenRAW"
    MakeButton ws, ws.Range("G3"), "Refresh All Views", "UI_RefreshAllViews"
    MakeButton ws, ws.Range("I3"), "Test SQLite", "ENV_TestSQLiteConnection"

    ws.Range("A5").Value2 = "Active Equipment"
    ws.Range("C5").Value2 = "Due <= 30 days"
    ws.Range("E5").Value2 = "Overdue"
    ws.Range("G5").Value2 = "Active Projects"
    ws.Range("I5").Value2 = "RAW files"
    ws.Range("A5:I5").Font.Bold = True
    DefineName "s_active", ws.Range("A6")
    DefineName "s_due_soon", ws.Range("C6")
    DefineName "s_overdue", ws.Range("E6")
    DefineName "s_projects", ws.Range("G6")
    DefineName "s_raw_files", ws.Range("I6")
    ws.Range("A6:I6").Font.Size = 16
    ws.Range("A6:I6").Font.Bold = True
    DefineName "s_total", ws.Range("A7")
    DefineName "s_suspended", ws.Range("C7")
    DefineName "s_refresh", ws.Range("E7")
    ws.Range("A7").Value2 = ""
    ws.Range("B7").Value2 = "total/suspended shown after refresh notes"

    ws.Range("A9").Value2 = "External Manual Excel Sync"
    ws.Range("A9").Font.Bold = True
    ws.Range("A9").Font.Size = 12
    ws.Range("A10").Value2 = "ENV Equipment List.xlsm + Project List.xlsm seed/overlay into IAQ.db. Calibration Record only if the file exists."
    MakeButton ws, ws.Range("A11"), "Seed ENV Equipment List", "ENV_SyncFromManualWorkbook"
    MakeButton ws, ws.Range("C11"), "Seed Project List", "Project_SyncFromManualWorkbook"
    MakeButton ws, ws.Range("E11"), "Re-run Manual Seed Sync", "UI_RerunManualSeed"
    MakeButton ws, ws.Range("G11"), "Refresh statistics", "UI_RefreshDashboard"

    ws.Range("A13").Value2 = "import_log (latest)"
    ws.Range("A13").Font.Bold = True
    DefineName "s_import_anchor", ws.Range("A14")

    ws.Range("A20").Value2 = "Action Required (overdue + due soon)"
    ws.Range("A20").Font.Bold = True
    ws.Range("A20").Font.Size = 12
    DefineName "s_action_anchor", ws.Range("A21")
    MakeButton ws, ws.Range("G20"), "Jump to Equipment", "UI_JumpActionEquipment"

    ws.Columns("A").ColumnWidth = 22
    ws.Columns("B").ColumnWidth = 40
    ws.Columns("C").ColumnWidth = 18
    ws.Columns("D").ColumnWidth = 14
    ws.Columns("E").ColumnWidth = 14
    ws.Columns("F").ColumnWidth = 12
    ws.Columns("G").ColumnWidth = 18
    ws.Columns("H").ColumnWidth = 12
    ws.Columns("I").ColumnWidth = 14

End Sub

Public Sub UI_SetupAll(Optional ByVal quiet As Boolean = False)

    UI_Setup True
    ProjectUI_Setup True
    RawUI_Setup True
    DeleteObsoleteSheets
    On Error Resume Next
    UI_RefreshAllViews True
    On Error GoTo 0
    If Not quiet Then MsgBox "IAQ system UI ready." & vbCrLf & "Sheets: Home, Equipment, Projects, RAW (+ VeryHidden _SYS_STATE)." & vbCrLf & DatabasePath(), vbInformation, "IAQ system"

End Sub

Public Sub ColleagueEquipment_Setup(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set ws = GetSheet(SH_HOME)
    ws.Cells.Clear
    DeleteSheetButtons ws
    ws.Range("A1").Value2 = "ENV Equipment List (colleague manual)"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "Manual Excel list. Cover/seed into: " & DatabasePath()
    ws.Range("A3").Value2 = "Snowman UI workbook is IAQ system.xlsm (separate file)."
    ws.Range("A5").Value2 = "Edit Equip_List / Suspended as usual, then sync into IAQ DB."
    ws.Range("A5").Font.Bold = True
    MakeButton ws, ws.Range("A7"), "Sync Equip_List/Suspended to IAQ DB", "ENV_UpdateAllRecords"
    MakeButton ws, ws.Range("C7"), "Test SQLite connection", "ENV_TestSQLiteConnection"
    MakeButton ws, ws.Range("A9"), "Create / update database schema", "ENV_CreateDatabase"
    ws.Columns("A").ColumnWidth = 42
    ws.Columns("C").ColumnWidth = 30

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    If Not quiet Then MsgBox "Colleague equipment Home ready.", vbInformation, "Colleague Equipment Setup"

End Sub

Private Sub DeleteObsoleteSheets()

    Dim name As Variant
    Dim ws As Worksheet

    For Each name In Array("Editor", "Calibration", "Due_List", "Project_Home", "Project_Editor", "Project_Search", "RAW_Home", "RAW_Editor", "RAW_Search", "Equip_List", "Suspended", "OWC_equip", "WS", "Calduedate", "Code List", "Fixed Asset List", "AAR", "AAJ")
        On Error Resume Next
        Set ws = ThisWorkbook.Worksheets(CStr(name))
        If Not ws Is Nothing Then
            Application.DisplayAlerts = False
            ws.Delete
            Application.DisplayAlerts = True
        End If
        Set ws = Nothing
        On Error GoTo 0
    Next name

End Sub

Private Sub ApplySheetTheme(ByVal ws As Worksheet)

    ws.Cells.Font.Name = "Segoe UI"
    ws.Cells.Font.Size = 10
    ws.Tab.Color = RGB(71, 85, 105)

End Sub

Private Function GetSheet(ByVal sheetName As String) As Worksheet

    On Error Resume Next
    Set GetSheet = ThisWorkbook.Worksheets(sheetName)
    On Error GoTo 0
    If GetSheet Is Nothing Then
        Set GetSheet = ThisWorkbook.Worksheets.Add(After:=ThisWorkbook.Worksheets(ThisWorkbook.Worksheets.Count))
        GetSheet.Name = sheetName
    End If

End Function

Private Sub DefineName(ByVal nm As String, ByVal target As Range)

    On Error Resume Next
    ThisWorkbook.Names(nm).Delete
    On Error GoTo 0
    ThisWorkbook.Names.Add Name:=nm, RefersTo:="=" & target.Address(External:=True)

End Sub

Private Sub MakeButton(ByVal ws As Worksheet, ByVal anchor As Range, ByVal caption As String, ByVal macroName As String)

    Dim btn As Button
    Set btn = ws.Buttons.Add(anchor.Left, anchor.Top, 150, 26)
    btn.Caption = caption
    btn.OnAction = macroName
    btn.Font.Size = 10

End Sub

Private Sub DeleteSheetButtons(ByVal ws As Worksheet)

    Dim btn As Button
    For Each btn In ws.Buttons
        btn.Delete
    Next btn

End Sub

Private Function FRange(ByVal nm As String) As Range
    Set FRange = ThisWorkbook.Names(nm).RefersToRange
End Function

Private Function FormText(ByVal nm As String) As String
    Dim value As Variant
    value = FRange(nm).Value2
    If IsError(value) Or IsEmpty(value) Or IsNull(value) Then Exit Function
    FormText = Trim$(CStr(value))
End Function

Private Function FormKey(ByVal nm As String) As String
    Dim key As String
    key = UCase$(FormText(nm))
    If Len(key) = 0 Then Fail "Enter an Equipment No. first."
    If Not key Like "EM-EQ-*" Then Fail "Equipment No. must look like EM-EQ-0123 (prefix EM-EQ-)."
    FormKey = key
End Function

Private Sub SetStatus(ByVal nm As String, ByVal message As String)
    On Error Resume Next
    FRange(nm).Value2 = message
    On Error GoTo 0
End Sub

Public Sub UI_OpenHome()
    ThisWorkbook.Worksheets(SH_HOME).Activate
End Sub

Public Sub UI_OpenEquipment()
    ThisWorkbook.Worksheets(SH_EQUIP).Activate
    ThisWorkbook.Worksheets(SH_EQUIP).Range("B3").Select
End Sub

Public Sub UI_OpenEditor()
    UI_OpenEquipment
End Sub

Public Sub UI_OpenCalibration()
    UI_OpenEquipment
    On Error Resume Next
    FRange("c_date").Select
    On Error GoTo 0
End Sub

Public Sub UI_ClearForm(Optional ByVal quiet As Boolean = False)
    Dim fields As Collection
    Dim field As Variant
    Dim seq As Long
    Set fields = FieldMappings()
    FRange("f_equipment_no").ClearContents
    For Each field In fields
        FRange("f_" & CStr(field(0))).ClearContents
    Next field
    For seq = 1 To 3
        FRange("f_req" & seq).ClearContents
        FRange("f_int" & seq).ClearContents
        FRange("f_by" & seq).ClearContents
    Next seq
    FRange("f_record_status").Value2 = "ACTIVE"
    On Error Resume Next
    FRange("f_seed_badge").ClearContents
    On Error GoTo 0
    SetStatus "f_status_info", "Form cleared."
End Sub

Public Sub UI_NewEquipment(Optional ByVal quiet As Boolean = False)
    UI_ClearForm True
    UI_OpenEquipment
    FRange("f_equipment_no").Select
    SetStatus "f_status_info", "NEW mode: enter Equipment No. (EM-EQ-...) then Save."
    If Not quiet Then MsgBox "New equipment mode." & vbCrLf & "Enter Equipment No. then Save to IAQ.db.", vbInformation, "New Equipment"
End Sub

Public Sub UI_ResetEquipmentFilter(Optional ByVal quiet As Boolean = False)
    On Error Resume Next
    FRange("eq_search").ClearContents
    FRange("eq_status_filter").Value2 = "ACTIVE"
    FRange("eq_due_only").Value2 = "NO"
    On Error GoTo 0
    UI_ApplyEquipmentFilter quiet
End Sub

Public Sub UI_ApplyEquipmentFilter(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim sql As String
    Dim search As String
    Dim statusFilter As String
    Dim dueOnly As String
    Dim rows As Collection
    Dim values As Variant
    Dim r As Long
    Dim c As Long
    Dim message As String
    Dim bindValues As Collection
    Dim args() As Variant
    Dim i As Long
    Dim likeValue As String

    On Error GoTo Failed
    Set ws = ThisWorkbook.Worksheets(SH_EQUIP)
    search = Trim$(FormText("eq_search"))
    statusFilter = UCase$(Trim$(FormText("eq_status_filter")))
    dueOnly = UCase$(Trim$(FormText("eq_due_only")))
    If Len(statusFilter) = 0 Then statusFilter = "ACTIVE"
    If Len(dueOnly) = 0 Then dueOnly = "NO"

    sql = "SELECT equipment_no,equipment_description,IFNULL(manufacturer,'') || ' / ' || IFNULL(type_model,''),serial_number,"
    sql = sql & "CASE WHEN next_full_calibration_date IS NULL AND next_point_calibration_date IS NULL THEN NULL "
    sql = sql & "WHEN next_full_calibration_date IS NULL THEN next_point_calibration_date "
    sql = sql & "WHEN next_point_calibration_date IS NULL THEN next_full_calibration_date "
    sql = sql & "WHEN next_full_calibration_date < next_point_calibration_date THEN next_full_calibration_date "
    sql = sql & "ELSE next_point_calibration_date END AS next_due,record_status FROM equipment WHERE 1=1"
    Set bindValues = New Collection

    If statusFilter = "ACTIVE" Or statusFilter = "SUSPENDED" Then
        sql = sql & " AND record_status=?"
        bindValues.Add statusFilter
    End If

    If dueOnly = "YES" Then
        sql = sql & " AND (next_full_calibration_date IS NOT NULL OR next_point_calibration_date IS NOT NULL)"
        sql = sql & " AND date(CASE WHEN next_full_calibration_date IS NULL THEN next_point_calibration_date WHEN next_point_calibration_date IS NULL THEN next_full_calibration_date WHEN next_full_calibration_date < next_point_calibration_date THEN next_full_calibration_date ELSE next_point_calibration_date END) <= date('now','+30 days')"
    End If

    If Len(search) > 0 Then
        likeValue = "%" & search & "%"
        sql = sql & " AND (equipment_no LIKE ? OR IFNULL(equipment_description,'') LIKE ? OR IFNULL(serial_number,'') LIKE ? OR IFNULL(manufacturer,'') LIKE ? OR IFNULL(type_model,'') LIKE ?)"
        For i = 1 To 5
            bindValues.Add likeValue
        Next i
    End If

    sql = sql & " ORDER BY equipment_no LIMIT 500;"

    OpenDB DatabasePath()
    If bindValues.Count = 0 Then
        Set rows = QueryRows(sql)
    Else
        ReDim args(0 To bindValues.Count - 1)
        For i = 1 To bindValues.Count
            args(i - 1) = bindValues(i)
        Next i
        Set rows = QueryRows(sql, args)
    End If
    CloseDB

    ws.Range(ws.Cells(LIST_FIRST, 2), ws.Cells(500, 7)).ClearContents
    For r = 2 To rows.Count
        values = rows(r)
        For c = 0 To UBound(values)
            If Not IsNull(values(c)) Then ws.Cells(LIST_FIRST + r - 2, c + 2).Value2 = values(c)
        Next c
    Next r

    ApplyDueConditionalFormat ws
    SetStatus "f_status_info", "Listed " & (rows.Count - 1) & " equipment row(s)."
    If Not quiet Then MsgBox "Listed " & (rows.Count - 1) & " equipment row(s).", vbInformation, "Equipment Filter"
    Exit Sub

Failed:
    CloseDB
    message = Err.Description
    SetStatus "f_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "Equipment Filter Failed"
End Sub

Private Sub ApplyDueConditionalFormat(ByVal ws As Worksheet)
    Dim lastRow As Long
    Dim rng As Range
    lastRow = ws.Cells(ws.Rows.Count, 6).End(xlUp).Row
    If lastRow < LIST_FIRST Then Exit Sub
    Set rng = ws.Range(ws.Cells(LIST_FIRST, 6), ws.Cells(lastRow, 6))
    rng.FormatConditions.Delete
    With rng.FormatConditions.Add(Type:=xlCellValue, Operator:=xlLess, Formula1:="=TODAY()")
        .Interior.Color = RGB(254, 226, 226)
        .Font.Color = RGB(153, 27, 27)
    End With
    With rng.FormatConditions.Add(Type:=xlCellValue, Operator:=xlBetween, Formula1:="=TODAY()", Formula2:="=TODAY()+30")
        .Interior.Color = RGB(254, 243, 199)
        .Font.Color = RGB(146, 64, 14)
    End With
End Sub

Public Sub UI_LoadSelectedEquipment(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim key As String
    Dim r As Long
    Set ws = ThisWorkbook.Worksheets(SH_EQUIP)
    r = ActiveCell.Row
    If r < LIST_FIRST Then
        If Not quiet Then MsgBox "Select a row in the master list first.", vbExclamation, "Load Selected"
        Exit Sub
    End If
    key = Trim$(CStr(ws.Cells(r, 2).Value2))
    If Len(key) = 0 Then Exit Sub
    FRange("f_equipment_no").Value2 = key
    On Error Resume Next
    FRange("sys_selected_equipment").Value2 = key
    On Error GoTo 0
    UI_LoadEquipment quiet
End Sub

Public Sub UI_SheetSelectionChange(ByVal Sh As Object, ByVal Target As Range)
    Dim key As String
    If Sh Is Nothing Then Exit Sub
    If StrComp(Sh.Name, SH_EQUIP, vbTextCompare) <> 0 Then Exit Sub
    If Target.Rows.Count > 1 Or Target.Columns.Count > 1 Then Exit Sub
    If Target.Row < LIST_FIRST Then Exit Sub
    If Target.Column < 2 Or Target.Column > 7 Then Exit Sub
    key = Trim$(CStr(Sh.Cells(Target.Row, 2).Value2))
    If Len(key) = 0 Then Exit Sub
    If StrComp(key, FormText("f_equipment_no"), vbTextCompare) = 0 Then Exit Sub
    On Error Resume Next
    FRange("f_equipment_no").Value2 = key
    FRange("sys_selected_equipment").Value2 = key
    UI_LoadEquipment True
    On Error GoTo 0
End Sub

Public Sub UI_LoadEquipment(Optional ByVal quiet As Boolean = False)
    Dim key As String
    Dim rows As Collection
    Dim reqs As Collection
    Dim header As Variant
    Dim rowData As Variant
    Dim reqRow As Variant
    Dim idx As Object
    Dim i As Long
    Dim seq As Long
    Dim fields As Collection
    Dim field As Variant
    Dim nm As String
    Dim info As String
    Dim sourceSheet As String

    On Error GoTo Failed
    key = FormKey("f_equipment_no")
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT * FROM equipment WHERE equipment_no=?;", Array(key))
    If rows.Count < 2 Then
        CloseDB
        SetStatus "f_status_info", "Not found: " & key
        If Not quiet Then MsgBox "Equipment not found: " & key, vbExclamation, "Load"
        Exit Sub
    End If
    header = rows(1)
    rowData = rows(2)
    Set idx = CreateObject("Scripting.Dictionary")
    idx.CompareMode = vbTextCompare
    For i = LBound(header) To UBound(header)
        idx(CStr(header(i))) = i
    Next i
    UI_ClearForm True
    FRange("f_equipment_no").Value2 = key
    Set fields = FieldMappings()
    For Each field In fields
        nm = CStr(field(0))
        If idx.Exists(nm) Then
            If Not IsNull(rowData(idx(nm))) Then FRange("f_" & nm).Value2 = rowData(idx(nm))
        End If
    Next field
    If idx.Exists("record_status") Then
        If Not IsNull(rowData(idx("record_status"))) Then FRange("f_record_status").Value2 = CStr(rowData(idx("record_status")))
    End If
    sourceSheet = ""
    If idx.Exists("source_sheet") Then
        If Not IsNull(rowData(idx("source_sheet"))) Then sourceSheet = CStr(rowData(idx("source_sheet")))
    End If
    If Len(sourceSheet) > 0 Then
        FRange("f_seed_badge").Value2 = "Seed-Managed (" & sourceSheet & ")"
    Else
        FRange("f_seed_badge").Value2 = "UI / local"
    End If
    Set reqs = QueryRows("SELECT requirement_sequence,calibration_requirement,calibration_interval,calibration_by FROM calibration_requirement WHERE equipment_no=? ORDER BY requirement_sequence;", Array(key))
    For seq = 1 To 3
        FRange("f_req" & seq).ClearContents
        FRange("f_int" & seq).ClearContents
        FRange("f_by" & seq).ClearContents
    Next seq
    For i = 2 To reqs.Count
        reqRow = reqs(i)
        seq = CLng(Val(CStr(reqRow(0))))
        If seq >= 1 And seq <= 3 Then
            If Not IsNull(reqRow(1)) Then FRange("f_req" & seq).Value2 = reqRow(1)
            If Not IsNull(reqRow(2)) Then FRange("f_int" & seq).Value2 = reqRow(2)
            If Not IsNull(reqRow(3)) Then FRange("f_by" & seq).Value2 = reqRow(3)
        End If
    Next i
    CloseDB
    info = "Loaded " & key
    SetStatus "f_status_info", info
    If Not quiet Then MsgBox info, vbInformation, "Load"
    Exit Sub
Failed:
    CloseDB
    SetStatus "f_status_info", Err.Description
    If Not quiet Then MsgBox Err.Description, vbCritical, "Load Failed"
End Sub

Public Sub UI_SaveEquipment(Optional ByVal quiet As Boolean = False)
    Dim key As String
    Dim status As String
    Dim fields As Collection
    Dim field As Variant
    Dim values() As Variant
    Dim names As String
    Dim placeholders As String
    Dim updates As String
    Dim count As Long
    Dim sql As String
    Dim seq As Long
    Dim v1 As Variant
    Dim v2 As Variant
    Dim v3 As Variant
    Dim nm As String
    Dim inTransaction As Boolean
    Dim message As String

    On Error GoTo Failed
    key = FormKey("f_equipment_no")
    status = UCase$(FormText("f_record_status"))
    If status <> "SUSPENDED" Then status = "ACTIVE"
    BackupDatabase
    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    Set fields = FieldMappings()
    ReDim values(0 To fields.Count + 3)
    names = "equipment_no"
    placeholders = "?"
    updates = ""
    values(0) = key
    count = 1
    For Each field In fields
        nm = CStr(field(0))
        names = names & "," & nm
        placeholders = placeholders & ",?"
        updates = updates & nm & "=excluded." & nm & ","
        values(count) = ConvertCell(FRange("f_" & nm), CStr(field(2)))
        count = count + 1
    Next field
    names = names & ",record_status,source_sheet,source_row"
    placeholders = placeholders & ",?,?,?"
    values(count) = status
    values(count + 1) = "UI"
    values(count + 2) = 0
    ReDim Preserve values(0 To count + 2)
    updates = updates & "record_status=excluded.record_status,source_sheet=excluded.source_sheet,source_row=excluded.source_row,updated_at=CURRENT_TIMESTAMP"
    RunSQL "INSERT INTO equipment(" & names & ") VALUES(" & placeholders & ") ON CONFLICT(equipment_no) DO UPDATE SET " & updates & ";", values
    For seq = 1 To 3
        v1 = ConvertCell(FRange("f_req" & seq), "TEXT")
        v2 = ConvertCell(FRange("f_int" & seq), "TEXT")
        v3 = ConvertCell(FRange("f_by" & seq), "TEXT")
        If IsNull(v1) And IsNull(v2) And IsNull(v3) Then
            RunSQL "DELETE FROM calibration_requirement WHERE equipment_no=? AND requirement_sequence=?;", Array(key, seq)
        Else
            sql = "INSERT INTO calibration_requirement(equipment_no,requirement_sequence,calibration_requirement,calibration_interval,calibration_by) VALUES(?,?,?,?,?)"
            sql = sql & " ON CONFLICT(equipment_no,requirement_sequence) DO UPDATE SET calibration_requirement=excluded.calibration_requirement,calibration_interval=excluded.calibration_interval,calibration_by=excluded.calibration_by,updated_at=CURRENT_TIMESTAMP;"
            RunSQL sql, Array(key, seq, v1, v2, v3)
        End If
    Next seq
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB
    UI_RefreshDropdownCaches True
    UI_ApplyEquipmentFilter True
    SetStatus "f_status_info", "Saved " & key & " (" & status & ") to IAQ.db"
    If Not quiet Then MsgBox "Saved " & key & " (" & status & ").", vbInformation, "Save"
    Exit Sub
Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    SetStatus "f_status_info", "Save failed: " & message
    If Not quiet Then MsgBox message, vbCritical, "Save Failed"
End Sub

Public Sub UI_ToggleSuspend(Optional ByVal quiet As Boolean = False)
    Dim key As String
    Dim rows As Collection
    Dim cur As String
    Dim newStatus As String
    Dim message As String
    On Error GoTo Failed
    key = FormKey("f_equipment_no")
    BackupDatabase
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT record_status FROM equipment WHERE equipment_no=?;", Array(key))
    If rows.Count < 2 Then
        CloseDB
        Fail "Equipment not found: " & key
    End If
    cur = UCase$(CStr(rows(2)(0)))
    If cur = "SUSPENDED" Then newStatus = "ACTIVE" Else newStatus = "SUSPENDED"
    RunSQL "UPDATE equipment SET record_status=?, source_sheet=?, source_row=?, updated_at=CURRENT_TIMESTAMP WHERE equipment_no=?;", Array(newStatus, "UI", 0, key)
    CloseDB
    FRange("f_record_status").Value2 = newStatus
    UI_ApplyEquipmentFilter True
    SetStatus "f_status_info", key & " is now " & newStatus
    If Not quiet Then MsgBox key & " is now " & newStatus, vbInformation, "Status"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    If Not quiet Then MsgBox message, vbCritical, "Toggle Failed"
End Sub

Public Sub UI_LoadCalibration(Optional ByVal quiet As Boolean = False)
    Dim key As String
    Dim rows As Collection
    Dim ws As Worksheet
    Dim anchor As Range
    Dim header As Variant
    Dim values As Variant
    Dim i As Long
    Dim j As Long
    Dim message As String
    On Error GoTo Failed
    key = FormKey("f_equipment_no")
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT calibration_date,calibration_type,next_due_date,calibrated_by,calibration_company,certificate_number,result,remark FROM calibration_history WHERE equipment_no=? ORDER BY calibration_date DESC, calibration_id DESC;", Array(key))
    CloseDB
    Set ws = ThisWorkbook.Worksheets(SH_EQUIP)
    Set anchor = FRange("eq_hist_anchor")
    ws.Range(anchor, anchor.Offset(200, 8)).ClearContents
    If rows.Count >= 1 Then
        header = rows(1)
        For j = 0 To UBound(header)
            anchor.Offset(0, j).Value2 = header(j)
            anchor.Offset(0, j).Font.Bold = True
        Next j
        For i = 2 To rows.Count
            values = rows(i)
            For j = 0 To UBound(values)
                If Not IsNull(values(j)) Then anchor.Offset(i - 1, j).Value2 = values(j)
            Next j
        Next i
    End If
    SetStatus "c_status_info", "History rows: " & (rows.Count - 1)
    If Not quiet Then MsgBox "Loaded calibration history for " & key, vbInformation, "Calibration"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    If Not quiet Then MsgBox message, vbCritical, "Calibration Load Failed"
End Sub

Public Sub UI_AddCalibration(Optional ByVal quiet As Boolean = False)
    Dim key As String
    Dim calType As String
    Dim calDate As String
    Dim nextDue As Variant
    Dim updateFlag As Boolean
    Dim intervalColumn As String
    Dim dateColumn As String
    Dim nextColumn As String
    Dim checkRows As Collection
    Dim months As Long
    Dim message As String
    On Error GoTo Failed
    key = FormKey("f_equipment_no")
    calType = UCase$(Trim$(FormText("c_type")))
    calDate = Trim$(FormText("c_date"))
    If Len(calDate) = 0 Then Fail "Enter a calibration date."
    If calType = "POINT CHECK" Or calType = "POINT" Then
        calType = "POINT CHECK"
        intervalColumn = "point_calibration_interval_months"
        dateColumn = "point_calibration_date"
        nextColumn = "next_point_calibration_date"
    Else
        calType = "FULL"
        intervalColumn = "full_calibration_interval_months"
        dateColumn = "full_calibration_date"
        nextColumn = "next_full_calibration_date"
    End If
    updateFlag = (UCase$(FormText("c_update_equipment")) <> "NO")
    nextDue = ConvertCell(FRange("c_next_due"), "DATE")
    BackupDatabase
    OpenDB DatabasePath()
    Set checkRows = QueryRows("SELECT " & intervalColumn & " FROM equipment WHERE equipment_no=?;", Array(key))
    If checkRows.Count < 2 Then
        CloseDB
        Fail key & " does not exist. Save it first."
    End If
    If IsNull(nextDue) And updateFlag Then
        If Not IsNull(checkRows(2)(0)) Then
            months = CLng(Val(CStr(checkRows(2)(0))))
            If months > 0 Then nextDue = Format$(DateAdd("m", months, CDate(calDate)), "yyyy-mm-dd")
        End If
    End If
    RunSQL "INSERT INTO calibration_history(equipment_no,calibration_type,calibration_date,next_due_date,calibrated_by,calibration_company,certificate_number,result,remark) VALUES(?,?,?,?,?,?,?,?,?);", Array(key, calType, calDate, nextDue, ConvertCell(FRange("c_by"), "TEXT"), ConvertCell(FRange("c_company"), "TEXT"), ConvertCell(FRange("c_cert"), "TEXT"), ConvertCell(FRange("c_result"), "TEXT"), ConvertCell(FRange("c_remark"), "TEXT"))
    If updateFlag Then RunSQL "UPDATE equipment SET " & dateColumn & "=?, " & nextColumn & "=?, updated_at=CURRENT_TIMESTAMP WHERE equipment_no=?;", Array(calDate, nextDue, key)
    CloseDB
    UI_LoadEquipment True
    UI_LoadCalibration True
    SetStatus "c_status_info", "Calibration saved for " & key
    If Not quiet Then MsgBox "Calibration saved.", vbInformation, "Calibration"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    If Not quiet Then MsgBox message, vbCritical, "Calibration Save Failed"
End Sub

Public Sub UI_ExportEquipmentList(Optional ByVal quiet As Boolean = False)
    Dim path As String
    Dim ws As Worksheet
    Dim exportWb As Workbook
    Dim lastRow As Long
    On Error GoTo Failed
    Set ws = ThisWorkbook.Worksheets(SH_EQUIP)
    lastRow = ws.Cells(ws.Rows.Count, 2).End(xlUp).Row
    If lastRow < LIST_HEADER Then Fail "Nothing to export. Apply Filter first."
    path = ThisWorkbook.Path & Application.PathSeparator & "Equipment_Export_" & Format$(Now, "yyyymmdd_hhnnss") & ".xlsx"
    Set exportWb = Application.Workbooks.Add
    ws.Range(ws.Cells(LIST_HEADER, 2), ws.Cells(lastRow, 7)).Copy
    exportWb.Worksheets(1).Range("A1").PasteSpecial xlPasteValues
    Application.CutCopyMode = False
    exportWb.Worksheets(1).Name = "Equipment"
    exportWb.SaveAs path, FileFormat:=51
    exportWb.Close False
    If Not quiet Then MsgBox "Exported filtered list:" & vbCrLf & path, vbInformation, "Export"
    Exit Sub
Failed:
    On Error Resume Next
    If Not exportWb Is Nothing Then exportWb.Close False
    On Error GoTo 0
    If Not quiet Then MsgBox Err.Description, vbCritical, "Export Failed"
End Sub

Public Sub UI_RefreshDropdownCaches(Optional ByVal quiet As Boolean = False)
    Dim rows As Collection
    Dim sys As Worksheet
    Dim i As Long
    Dim values As Variant
    On Error GoTo Failed
    Set sys = ThisWorkbook.Worksheets(SH_SYS)
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT equipment_no FROM equipment WHERE record_status='ACTIVE' ORDER BY equipment_no;")
    sys.Range("A9:A500").ClearContents
    For i = 2 To rows.Count
        values = rows(i)
        If Not IsNull(values(0)) Then sys.Cells(7 + i, 1).Value2 = values(0)
    Next i
    Set rows = QueryRows("SELECT DISTINCT serial_number FROM equipment WHERE record_status='ACTIVE' AND IFNULL(serial_number,'') NOT IN ('','-') ORDER BY serial_number;")
    sys.Range("C9:C500").ClearContents
    For i = 2 To rows.Count
        values = rows(i)
        If Not IsNull(values(0)) Then sys.Cells(7 + i, 3).Value2 = values(0)
    Next i
    Set rows = QueryRows("SELECT project_key FROM project WHERE record_status='ACTIVE' ORDER BY project_key;")
    sys.Range("E9:E500").ClearContents
    For i = 2 To rows.Count
        values = rows(i)
        If Not IsNull(values(0)) Then sys.Cells(7 + i, 5).Value2 = values(0)
    Next i
    CloseDB
    Exit Sub
Failed:
    CloseDB
    If Not quiet Then MsgBox Err.Description, vbCritical, "Dropdown Cache Failed"
End Sub

Public Sub UI_RefreshDashboard(Optional ByVal quiet As Boolean = False)
    Dim message As String
    Dim ws As Worksheet
    Dim rows As Collection
    Dim anchor As Range
    Dim i As Long
    Dim j As Long
    Dim values As Variant
    Dim header As Variant
    On Error GoTo Failed
    OpenDB DatabasePath()
    FRange("s_db_path").Value2 = DatabasePath()
    FRange("s_db_status").Value2 = "Connected"
    FRange("s_active").Value2 = ScalarLong("SELECT COUNT(*) FROM equipment WHERE record_status='ACTIVE';")
    FRange("s_total").Value2 = ScalarLong("SELECT COUNT(*) FROM equipment;")
    FRange("s_suspended").Value2 = ScalarLong("SELECT COUNT(*) FROM equipment WHERE record_status='SUSPENDED';")
    FRange("s_overdue").Value2 = ScalarLong(EarliestDueSql("overdue"))
    FRange("s_due_soon").Value2 = ScalarLong(EarliestDueSql("soon"))
    On Error Resume Next
    FRange("s_projects").Value2 = ScalarLong("SELECT COUNT(*) FROM project WHERE record_status='ACTIVE';")
    FRange("s_raw_files").Value2 = ScalarLong("SELECT COUNT(*) FROM raw_file WHERE import_status <> 'DELETED';")
    On Error GoTo Failed
    FRange("s_refresh").Value2 = Format$(Now, "yyyy-mm-dd hh:nn:ss")

    Set ws = ThisWorkbook.Worksheets(SH_HOME)
    Set anchor = FRange("s_import_anchor")
    ws.Range(anchor, anchor.Offset(5, 8)).ClearContents
    Set rows = QueryRows("SELECT workbook_name,import_started_at,import_completed_at,records_processed,records_failed,imported_by,result FROM import_log ORDER BY import_id DESC LIMIT 5;")
    If rows.Count >= 1 Then
        header = rows(1)
        For j = 0 To UBound(header)
            anchor.Offset(0, j).Value2 = header(j)
            anchor.Offset(0, j).Font.Bold = True
        Next j
        For i = 2 To rows.Count
            values = rows(i)
            For j = 0 To UBound(values)
                If Not IsNull(values(j)) Then anchor.Offset(i - 1, j).Value2 = values(j)
            Next j
        Next i
    End If

    Set anchor = FRange("s_action_anchor")
    ws.Range(anchor, anchor.Offset(200, 6)).ClearContents
    Set rows = QueryRows(ActionRequiredSql())
    If rows.Count >= 1 Then
        header = rows(1)
        For j = 0 To UBound(header)
            anchor.Offset(0, j).Value2 = header(j)
            anchor.Offset(0, j).Font.Bold = True
        Next j
        For i = 2 To rows.Count
            values = rows(i)
            For j = 0 To UBound(values)
                If Not IsNull(values(j)) Then anchor.Offset(i - 1, j).Value2 = values(j)
            Next j
        Next i
    End If
    CloseDB
    Exit Sub
Failed:
    CloseDB
    On Error Resume Next
    FRange("s_db_status").Value2 = "Error"
    On Error GoTo 0
    If Not quiet Then MsgBox Err.Description, vbCritical, "Refresh Failed"
End Sub

Private Function EarliestDueExpr() As String
    EarliestDueExpr = "CASE WHEN next_full_calibration_date IS NULL AND next_point_calibration_date IS NULL THEN NULL WHEN next_full_calibration_date IS NULL THEN next_point_calibration_date WHEN next_point_calibration_date IS NULL THEN next_full_calibration_date WHEN next_full_calibration_date < next_point_calibration_date THEN next_full_calibration_date ELSE next_point_calibration_date END"
End Function

Private Function EarliestDueSql(ByVal kind As String) As String
    Dim expr As String
    expr = EarliestDueExpr()
    If kind = "overdue" Then
        EarliestDueSql = "SELECT COUNT(*) FROM equipment WHERE record_status='ACTIVE' AND (" & expr & ") IS NOT NULL AND date(" & expr & ") < date('now')"
    Else
        EarliestDueSql = "SELECT COUNT(*) FROM equipment WHERE record_status='ACTIVE' AND (" & expr & ") IS NOT NULL AND date(" & expr & ") >= date('now') AND date(" & expr & ") <= date('now','+30 days')"
    End If
End Function

Private Function ActionRequiredSql() As String
    Dim expr As String
    expr = EarliestDueExpr()
    ActionRequiredSql = "SELECT equipment_no,equipment_description,serial_number,next_full_calibration_date,next_point_calibration_date," & expr & " AS next_due, CAST(julianday(" & expr & ") - julianday('now') AS INTEGER) AS days_remaining FROM equipment WHERE record_status='ACTIVE' AND (" & expr & ") IS NOT NULL AND date(" & expr & ") <= date('now','+30 days') ORDER BY next_due LIMIT 200;"
End Function

Public Sub UI_JumpActionEquipment(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim key As String
    Dim r As Long
    Set ws = ThisWorkbook.Worksheets(SH_HOME)
    r = ActiveCell.Row
    If r < 22 Then
        UI_OpenEquipment
        Exit Sub
    End If
    key = Trim$(CStr(ws.Cells(r, 1).Value2))
    If Len(key) = 0 Then
        UI_OpenEquipment
        Exit Sub
    End If
    UI_OpenEquipment
    FRange("f_equipment_no").Value2 = key
    UI_LoadEquipment quiet
End Sub

Public Sub UI_RerunManualSeed(Optional ByVal quiet As Boolean = False)
    ENV_SyncFromManualWorkbook quiet
    Project_SyncFromManualWorkbook quiet
    UI_RefreshAllViews True
End Sub

Public Sub UI_RefreshAllViews(Optional ByVal quiet As Boolean = False)
    UI_RefreshDropdownCaches True
    UI_RefreshDashboard True
    On Error Resume Next
    UI_ApplyEquipmentFilter True
    ProjectUI_ApplyFilter True
    RawUI_ApplyFilter True
    On Error GoTo 0
    If Not quiet Then MsgBox "All views refreshed.", vbInformation, "Refresh"
End Sub

Public Sub UI_ShowDueList(Optional ByVal quiet As Boolean = False)
    FRange("eq_status_filter").Value2 = "ACTIVE"
    FRange("eq_due_only").Value2 = "YES"
    UI_ApplyEquipmentFilter quiet
    UI_OpenEquipment
End Sub

Private Function ScalarLong(ByVal sql As String) As Long
    Dim rows As Collection
    Set rows = QueryRows(sql)
    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then ScalarLong = CLng(Val(CStr(rows(2)(0))))
    End If
End Function

Private Sub BackupDatabase()
    Dim src As String
    Dim folder As String
    Dim dst As String
    Dim files As Collection
    Dim f As String
    Dim i As Long
    Dim oldest As String
    Dim oldestTime As Date
    src = DatabasePath()
    If Len(Dir$(src)) = 0 Then Exit Sub
    folder = ArchiveDbFolder()
    dst = folder & Application.PathSeparator & "IAQ_" & Format$(Now, "yyyymmdd_hhnnss") & ".db"
    FileCopy src, dst
    Set files = New Collection
    f = Dir$(folder & Application.PathSeparator & "IAQ_*.db")
    Do While Len(f) > 0
        files.Add f
        f = Dir$
    Loop
    Do While files.Count > 10
        oldest = CStr(files(1))
        oldestTime = FileDateTime(folder & Application.PathSeparator & oldest)
        For i = 2 To files.Count
            If FileDateTime(folder & Application.PathSeparator & CStr(files(i))) < oldestTime Then
                oldest = CStr(files(i))
                oldestTime = FileDateTime(folder & Application.PathSeparator & oldest)
            End If
        Next i
        Kill folder & Application.PathSeparator & oldest
        For i = files.Count To 1 Step -1
            If CStr(files(i)) = oldest Then files.Remove i
        Next i
    Loop
End Sub

Public Sub UI_SelfTest(Optional ByVal quiet As Boolean = False)
    Dim key As String
    Dim rows As Collection
    Dim report As String
    On Error GoTo Failed
    key = "EM-EQ-TEST01"
    UI_Setup True
    UI_ClearForm True
    FRange("f_equipment_no").Value2 = key
    FRange("f_equipment_description").Value2 = "Self test instrument"
    FRange("f_manufacturer").Value2 = "TestMaker"
    FRange("f_remark").Value2 = "created by UI_SelfTest"
    FRange("f_record_status").Value2 = "ACTIVE"
    FRange("f_full_calibration_interval_months").Value2 = 12
    FRange("f_req1").Value2 = "Test requirement"
    FRange("f_int1").Value2 = "12 months"
    FRange("f_by1").Value2 = "Lab"
    UI_SaveEquipment True
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT equipment_description,record_status,remark FROM equipment WHERE equipment_no=?;", Array(key))
    Check (rows.Count = 2), "STEP1 equipment was not inserted"
    CloseDB
    FRange("c_type").Value2 = "FULL"
    FRange("c_date").Value2 = "2026-01-15"
    FRange("c_by").Value2 = "SelfTest"
    FRange("c_update_equipment").Value2 = "YES"
    UI_AddCalibration True
    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    RunSQL "DELETE FROM calibration_history WHERE equipment_no=?;", Array(key)
    RunSQL "DELETE FROM calibration_requirement WHERE equipment_no=?;", Array(key)
    RunSQL "DELETE FROM equipment_excel_raw WHERE equipment_no=?;", Array(key)
    RunSQL "DELETE FROM equipment WHERE equipment_no=?;", Array(key)
    RunSQL "COMMIT;"
    CloseDB
    report = "UI_SelfTest PASSED."
    SetStatus "f_status_info", report
    If Not quiet Then MsgBox report, vbInformation, "Self Test"
    Exit Sub
Failed:
    On Error Resume Next
    RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    report = "UI_SelfTest FAILED: " & Err.Description
    If Not quiet Then MsgBox report, vbCritical, "Self Test"
End Sub

Private Sub Check(ByVal condition As Boolean, ByVal message As String)
    If Not condition Then Fail message
End Sub
'''

# Continue in next write for pdb_ui and rdb_ui - file got long; split writes
w(VBA / "edb_ui.bas", EDB_UI)
print("edb_ui done")
