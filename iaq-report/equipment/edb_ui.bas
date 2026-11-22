Attribute VB_Name = "edb_ui"
Option Explicit

'==========================================================
' ENV Equipment UI layer (IAQ DB shared)
' Windows x64 + Excel VBA7 64-bit ONLY
'
' Requires module: edb.bas (database engine -> IAQ.db)
' Host workbook (Snowman UI): IAQ system.xlsm
' Also needs pdb.bas / pdb_ui.bas / rdb.bas / rdb_ui.bas in that workbook.
' Colleague manual lists (dual-track seed):
'   ENV Equipment List.xlsm
'   Project List.xlsm
' Requires file:   sqlite3.dll beside this workbook
'
' Run UI_SetupAll once in IAQ system.xlsm to build all UI sheets.
' On ENV Equipment List.xlsm run ColleagueEquipment_Setup instead.
'
' Data flow (plan A):
'   Save writes the SQLite database AND the source row in
'   Equip_List / Suspended, so ENV_UpdateAllRecords stays
'   consistent with UI edits.
'
' Public macros:
'   UI_Setup, UI_SetupAll, ColleagueEquipment_Setup
'   UI_LoadEquipment, UI_SaveEquipment
'   UI_NewEquipment, UI_ToggleSuspend, UI_ClearForm
'   UI_OpenEditor, UI_OpenCalibration
'   UI_LoadCalibration, UI_AddCalibration
'   UI_ShowDueList, UI_RefreshDashboard, UI_SelfTest
'
' No line-continuation characters are used.
'==========================================================

Private Const SH_HOME As String = "Home"
Private Const SH_EDITOR As String = "Editor"
Private Const SH_CAL As String = "Calibration"
Private Const SH_DUE As String = "Due_List"
Private Const SH_ACTIVE As String = "Equip_List"
Private Const SH_SUSP As String = "Suspended"
Private Const FORM_FIRST_ROW As Long = 6

'==========================================================
' One-time setup: builds all UI sheets, names and buttons
'==========================================================

Public Sub UI_Setup(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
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

    '---------------- Editor sheet ----------------

    Set ws = GetSheet(SH_EDITOR)
    ws.Cells.Clear
    DeleteSheetButtons ws

    ws.Range("A1").Value2 = "ENV Equipment Editor"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 14

    ws.Range("A3").Value2 = "Equipment No."
    ws.Range("A3").Font.Bold = True
    DefineName "f_equipment_no", ws.Range("B3")
    ws.Range("D3").Value2 = "Record Status"
    DefineName "f_record_status", ws.Range("E3")
    With ws.Range("E3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ACTIVE,SUSPENDED"
    End With
    ws.Range("E3").Value2 = "ACTIVE"
    DefineName "f_status_info", ws.Range("G3")
    ws.Range("G3").Value2 = "Ready. Run UI_Setup finished."

    ws.Range("A5").Value2 = "Equipment fields. Save writes the database AND the matching row in Equip_List / Suspended."
    ws.Range("A5").Font.Bold = True

    Set fields = FieldMappings()
    half = (fields.Count + 1) \ 2

    For i = 1 To fields.Count

        field = fields(i)

        If i <= half Then
            r = FORM_FIRST_ROW + i - 1
            ws.Cells(r, 1).Value2 = Split(CStr(field(1)), "|")(0)
            DefineName "f_" & CStr(field(0)), ws.Cells(r, 2)
        Else
            r = FORM_FIRST_ROW + i - half - 1
            ws.Cells(r, 4).Value2 = Split(CStr(field(1)), "|")(0)
            DefineName "f_" & CStr(field(0)), ws.Cells(r, 5)
        End If

    Next i

    On Error Resume Next
    With FRange("f_calibration_method").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="Internal,External"
    End With
    On Error GoTo 0

    reqRow = FORM_FIRST_ROW + half + 2

    ws.Cells(reqRow - 1, 1).Value2 = "Calibration requirements (blank requirement row removes it from the database)"
    ws.Cells(reqRow - 1, 1).Font.Bold = True
    ws.Cells(reqRow, 2).Value2 = "Requirement"
    ws.Cells(reqRow, 3).Value2 = "Interval"
    ws.Cells(reqRow, 4).Value2 = "Calibration By"
    ws.Range(ws.Cells(reqRow, 2), ws.Cells(reqRow, 4)).Font.Bold = True

    For seq = 1 To 3
        ws.Cells(reqRow + seq, 1).Value2 = "Requirement " & seq
        DefineName "f_req" & seq, ws.Cells(reqRow + seq, 2)
        DefineName "f_int" & seq, ws.Cells(reqRow + seq, 3)
        DefineName "f_by" & seq, ws.Cells(reqRow + seq, 4)
    Next seq

    btnRow = reqRow + 5

    MakeButton ws, ws.Cells(3, 7).Offset(1, 0), "Load equipment", "UI_LoadEquipment"
    MakeButton ws, ws.Cells(btnRow, 1), "Save (DB + sheet)", "UI_SaveEquipment"
    MakeButton ws, ws.Cells(btnRow, 3), "New equipment mode", "UI_NewEquipment"
    MakeButton ws, ws.Cells(btnRow, 5), "Suspend / Reactivate", "UI_ToggleSuspend"
    MakeButton ws, ws.Cells(btnRow, 7), "Clear form", "UI_ClearForm"

    ws.Columns("A").ColumnWidth = 30
    ws.Columns("B").ColumnWidth = 34
    ws.Columns("C").ColumnWidth = 16
    ws.Columns("D").ColumnWidth = 30
    ws.Columns("E").ColumnWidth = 34
    ws.Columns("G").ColumnWidth = 60

    '---------------- Home sheet ----------------

    Set ws = GetSheet(SH_HOME)
    ws.Cells.Clear
    DeleteSheetButtons ws

    ws.Range("A1").Value2 = "IAQ system"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "SQLite database: " & DatabasePath()
    ws.Range("A3").Value2 = "UI for Equipment / Project / RAW. Manual Excel lists seed this DB: ENV Equipment List.xlsm + Project List.xlsm"

    MakeButton ws, ws.Range("A5"), "Open equipment editor", "UI_OpenEditor"
    MakeButton ws, ws.Range("C5"), "Add new equipment", "UI_NewEquipment"
    MakeButton ws, ws.Range("A7"), "Calibration records", "UI_OpenCalibration"
    MakeButton ws, ws.Range("C7"), "Calibration due list", "UI_ShowDueList"
    MakeButton ws, ws.Range("A9"), "Project List home", "ProjectUI_OpenHome"
    MakeButton ws, ws.Range("C9"), "RAW data home", "RawUI_OpenHome"
    MakeButton ws, ws.Range("A11"), "Seed from ENV Equipment List.xlsm", "ENV_SyncFromManualWorkbook"
    MakeButton ws, ws.Range("C11"), "Seed from Project List.xlsm", "Project_SyncFromManualWorkbook"
    MakeButton ws, ws.Range("A13"), "Test SQLite connection", "ENV_TestSQLiteConnection"

    ws.Range("A16").Value2 = "Total equipment:"
    ws.Range("A17").Value2 = "Active:"
    ws.Range("A18").Value2 = "Suspended:"
    ws.Range("A19").Value2 = "Overdue calibrations:"
    ws.Range("A20").Value2 = "Projects (active):"
    ws.Range("A21").Value2 = "RAW files registered:"
    ws.Range("A22").Value2 = "Last refresh:"
    ws.Range("A16:A22").Font.Bold = True
    DefineName "s_total", ws.Range("B16")
    DefineName "s_active", ws.Range("B17")
    DefineName "s_suspended", ws.Range("B18")
    DefineName "s_overdue", ws.Range("B19")
    DefineName "s_projects", ws.Range("B20")
    DefineName "s_raw_files", ws.Range("B21")
    DefineName "s_refresh", ws.Range("B22")
    MakeButton ws, ws.Range("C16"), "Refresh statistics", "UI_RefreshDashboard"

    ws.Columns("A").ColumnWidth = 34
    ws.Columns("B").ColumnWidth = 30
    ws.Columns("C").ColumnWidth = 34

    '---------------- Calibration sheet ----------------

    Set ws = GetSheet(SH_CAL)
    ws.Cells.Clear
    DeleteSheetButtons ws

    ws.Range("A1").Value2 = "Calibration Records"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 14

    ws.Range("A3").Value2 = "Equipment No."
    ws.Range("A3").Font.Bold = True
    DefineName "c_equipment_no", ws.Range("B3")
    DefineName "c_status_info", ws.Range("D3")
    ws.Range("D3").Value2 = "Enter an equipment number, then Load history."
    MakeButton ws, ws.Range("C3").Offset(1, 0), "Load history", "UI_LoadCalibration"

    ws.Range("A5").Value2 = "Add a calibration record"
    ws.Range("A5").Font.Bold = True

    ws.Range("A6").Value2 = "Type (FULL / POINT CHECK)"
    DefineName "c_type", ws.Range("B6")
    With ws.Range("B6").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="FULL,POINT CHECK"
    End With
    ws.Range("B6").Value2 = "FULL"

    ws.Range("A7").Value2 = "Calibration date"
    DefineName "c_date", ws.Range("B7")
    ws.Range("A8").Value2 = "Next due date (blank = auto)"
    DefineName "c_next_due", ws.Range("B8")
    ws.Range("A9").Value2 = "Calibrated by"
    DefineName "c_by", ws.Range("B9")
    ws.Range("A10").Value2 = "Calibration company"
    DefineName "c_company", ws.Range("B10")
    ws.Range("A11").Value2 = "Certificate number"
    DefineName "c_cert", ws.Range("B11")
    ws.Range("A12").Value2 = "Result"
    DefineName "c_result", ws.Range("B12")
    ws.Range("A13").Value2 = "Remark"
    DefineName "c_remark", ws.Range("B13")
    ws.Range("A14").Value2 = "Update equipment dates (YES/NO)"
    DefineName "c_update_equipment", ws.Range("B14")
    With ws.Range("B14").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="YES,NO"
    End With
    ws.Range("B14").Value2 = "YES"

    MakeButton ws, ws.Range("A15").Offset(1, 0), "Save calibration record", "UI_AddCalibration"

    ws.Range("A18").Value2 = "History (newest first)"
    ws.Range("A18").Font.Bold = True

    ws.Columns("A").ColumnWidth = 32
    ws.Columns("B").ColumnWidth = 30
    ws.Columns("D").ColumnWidth = 60

    '---------------- Due list sheet ----------------

    Set ws = GetSheet(SH_DUE)
    ws.Cells.Clear
    ws.Range("A1").Value2 = "Press 'Calibration due list' on the Home sheet to fill this sheet."

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    If Not quiet Then MsgBox "Equipment UI sheets ready: Home, Editor, Calibration, Due_List." & vbCrLf & "For full hub also run ProjectUI_Setup + RawUI_Setup (or UI_SetupAll).", vbInformation, "UI Setup"

End Sub

Public Sub UI_SetupAll(Optional ByVal quiet As Boolean = False)

    UI_Setup True
    ProjectUI_Setup True
    RawUI_Setup True

    If Not quiet Then MsgBox "IAQ system UI ready." & vbCrLf & vbCrLf & "Workbook: IAQ system.xlsm" & vbCrLf & DatabasePath(), vbInformation, "IAQ system"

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
    ws.Range("A5").Value2 = "Edit Equip_List / Suspended as usual, then Sync to IAQ DB."
    ws.Range("A5").Font.Bold = True

    MakeButton ws, ws.Range("A7"), "Sync Equip_List/Suspended to IAQ DB", "ENV_UpdateAllRecords"
    MakeButton ws, ws.Range("C7"), "Test SQLite connection", "ENV_TestSQLiteConnection"
    MakeButton ws, ws.Range("A9"), "Create / refresh DB schema", "ENV_CreateDatabase"

    ws.Columns("A").ColumnWidth = 42
    ws.Columns("C").ColumnWidth = 30

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    If Not quiet Then MsgBox "Colleague equipment Home ready." & vbCrLf & "Use Sync after manual Excel edits.", vbInformation, "Colleague Equipment Setup"

End Sub

'==========================================================
' Setup helpers
'==========================================================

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

'==========================================================
' Form helpers
'==========================================================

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

'==========================================================
' Navigation
'==========================================================

Public Sub UI_OpenEditor()

    ThisWorkbook.Worksheets(SH_EDITOR).Activate
    ThisWorkbook.Worksheets(SH_EDITOR).Range("B3").Select

End Sub

Public Sub UI_OpenCalibration()

    ThisWorkbook.Worksheets(SH_CAL).Activate
    ThisWorkbook.Worksheets(SH_CAL).Range("B3").Select

End Sub

'==========================================================
' Clear / New
'==========================================================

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
    SetStatus "f_status_info", "Form cleared."

End Sub

Public Sub UI_NewEquipment(Optional ByVal quiet As Boolean = False)

    UI_ClearForm True
    ThisWorkbook.Worksheets(SH_EDITOR).Activate
    FRange("f_equipment_no").Select
    SetStatus "f_status_info", "NEW mode: enter a new Equipment No. (EM-EQ-...) and the fields, then press Save."

    If Not quiet Then MsgBox "New equipment mode." & vbCrLf & vbCrLf & "Enter a new Equipment No. (EM-EQ-...) and fill in the fields, then press Save." & vbCrLf & "The record is added to the database and appended to Equip_List (or Suspended).", vbInformation, "New Equipment"

End Sub

'==========================================================
' Load one equipment into the form
'==========================================================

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

    On Error GoTo Failed

    key = FormKey("f_equipment_no")

    OpenDB DatabasePath()

    Set rows = QueryRows("SELECT * FROM equipment WHERE equipment_no=?;", Array(key))

    If rows.Count < 2 Then
        CloseDB
        SetStatus "f_status_info", "Not found: " & key & " (use New equipment mode to create it)"
        If Not quiet Then MsgBox "Equipment not found in the database: " & key, vbExclamation, "Load"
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

    Set reqs = QueryRows("SELECT requirement_sequence,calibration_requirement,calibration_interval,calibration_by FROM calibration_requirement WHERE equipment_no=? ORDER BY requirement_sequence;", Array(key))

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
    If idx.Exists("source_sheet") Then
        If Not IsNull(rowData(idx("source_sheet"))) Then info = info & " | source: " & CStr(rowData(idx("source_sheet"))) & " row " & CStr(rowData(idx("source_row")))
    End If

    SetStatus "f_status_info", info
    If Not quiet Then MsgBox info, vbInformation, "Load"
    Exit Sub

Failed:
    CloseDB
    SetStatus "f_status_info", "Load failed: " & Err.Description
    If Not quiet Then MsgBox Err.Description, vbCritical, "Load Failed"

End Sub

'==========================================================
' Save: database upsert + source sheet row write-back
'==========================================================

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
    Dim ws As Worksheet
    Dim rowNumber As Long
    Dim located As Boolean
    Dim targetWs As Worksheet
    Dim inTransaction As Boolean
    Dim message As String

    On Error GoTo Failed

    key = FormKey("f_equipment_no")

    status = UCase$(FormText("f_record_status"))
    If status <> "SUSPENDED" Then status = "ACTIVE"

    'Locate the sheet row first. New equipment is appended before
    'the database write so source_sheet/source_row are correct.

    located = LocateEquipment(key, ws, rowNumber)

    If Not located Then

        If status = "SUSPENDED" Then
            Set targetWs = ThisWorkbook.Worksheets(SH_SUSP)
        Else
            Set targetWs = ThisWorkbook.Worksheets(SH_ACTIVE)
        End If

        AppendRowToSheet targetWs, key
        located = LocateEquipment(key, ws, rowNumber)

        If Not located Then Fail "Could not append " & key & " to " & targetWs.Name

    End If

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
    values(count + 1) = ws.Name
    values(count + 2) = rowNumber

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

    WriteBackFormToRow ws, rowNumber

    SetStatus "f_status_info", "Saved " & key & " (" & status & ") to the database and " & ws.Name & " row " & rowNumber
    If Not quiet Then MsgBox "Saved " & key & " (" & status & ")." & vbCrLf & vbCrLf & "Database updated." & vbCrLf & ws.Name & " row " & rowNumber & " updated.", vbInformation, "Save"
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

'==========================================================
' Source sheet helpers
'==========================================================

Private Function LocateEquipment(ByVal key As String, ByRef ws As Worksheet, ByRef rowNumber As Long) As Boolean

    Dim sheetName As Variant
    Dim candidate As Worksheet
    Dim headerRow As Long
    Dim headers As Object
    Dim keyColumn As Long
    Dim lastRow As Long
    Dim r As Long
    Dim raw As Variant

    For Each sheetName In Array(SH_ACTIVE, SH_SUSP)

        On Error Resume Next
        Set candidate = ThisWorkbook.Worksheets(CStr(sheetName))
        On Error GoTo 0

        If Not candidate Is Nothing Then

            headerRow = FindHeaderRow(candidate)

            If headerRow > 0 Then

                Set headers = HeaderMap(candidate, headerRow)
                keyColumn = FindColumn(headers, "Equipment No.|Equipment Number")
                lastRow = candidate.Cells(candidate.Rows.Count, keyColumn).End(xlUp).Row

                For r = headerRow + 1 To lastRow

                    raw = candidate.Cells(r, keyColumn).Value2

                    If Not IsError(raw) Then
                        If UCase$(Trim$(CStr(raw))) = key Then
                            Set ws = candidate
                            rowNumber = r
                            LocateEquipment = True
                            Exit Function
                        End If
                    End If

                Next r

            End If

        End If

        Set candidate = Nothing

    Next sheetName

End Function

Private Sub AppendRowToSheet(ByVal ws As Worksheet, ByVal key As String)

    Dim headerRow As Long
    Dim headers As Object
    Dim keyColumn As Long
    Dim newRow As Long

    headerRow = FindHeaderRow(ws)
    If headerRow = 0 Then Fail "Equipment No. header was not found in the first 30 rows of " & ws.Name

    Set headers = HeaderMap(ws, headerRow)
    keyColumn = FindColumn(headers, "Equipment No.|Equipment Number")
    newRow = ws.Cells(ws.Rows.Count, keyColumn).End(xlUp).Row + 1

    ws.Cells(newRow, keyColumn).Value2 = key

    WriteBackFormToRow ws, newRow

End Sub

Private Sub WriteBackFormToRow(ByVal ws As Worksheet, ByVal rowNumber As Long)

    Dim headerRow As Long
    Dim headers As Object
    Dim fields As Collection
    Dim field As Variant
    Dim col As Long
    Dim v As Variant
    Dim seq As Long

    headerRow = FindHeaderRow(ws)
    If headerRow = 0 Then Exit Sub

    Set headers = HeaderMap(ws, headerRow)
    Set fields = FieldMappings()

    For Each field In fields

        col = FindColumn(headers, CStr(field(1)))

        If col > 0 Then
            v = ConvertCell(FRange("f_" & CStr(field(0))), CStr(field(2)))
            If IsNull(v) Then
                ws.Cells(rowNumber, col).ClearContents
            Else
                ws.Cells(rowNumber, col).Value2 = v
            End If
        End If

    Next field

    For seq = 1 To 3
        WriteSheetText ws, headers, rowNumber, "Calibration Requirement(" & seq & ")", FRange("f_req" & seq)
        WriteSheetText ws, headers, rowNumber, "Calibration Interval(" & seq & ")", FRange("f_int" & seq)
        WriteSheetText ws, headers, rowNumber, "Calibration By(" & seq & ")", FRange("f_by" & seq)
    Next seq

End Sub

Private Sub WriteSheetText(ByVal ws As Worksheet, ByVal headers As Object, ByVal rowNumber As Long, ByVal aliases As String, ByVal source As Range)

    Dim col As Long
    Dim v As Variant

    col = FindColumn(headers, aliases)
    If col = 0 Then Exit Sub

    v = ConvertCell(source, "TEXT")

    If IsNull(v) Then
        ws.Cells(rowNumber, col).ClearContents
    Else
        ws.Cells(rowNumber, col).Value2 = v
    End If

End Sub

'==========================================================
' Database backup (keeps the 10 newest copies)
'==========================================================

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

    folder = ThisWorkbook.Path & Application.PathSeparator & "backup"
    If Len(Dir$(folder, vbDirectory)) = 0 Then MkDir folder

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

        For i = 1 To files.Count
            If CStr(files(i)) = oldest Then
                files.Remove i
                Exit For
            End If
        Next i

    Loop

End Sub

'==========================================================
' Suspend / reactivate: switch record_status and move the
' row between Equip_List and Suspended
'==========================================================

Public Sub UI_ToggleSuspend(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim newStatus As String
    Dim srcWs As Worksheet
    Dim tgtWs As Worksheet
    Dim srcRow As Long
    Dim tgtRow As Long
    Dim srcHeaderRow As Long
    Dim tgtHeaderRow As Long
    Dim srcHeaders As Object
    Dim tgtHeaders As Object
    Dim srcLastColumn As Long
    Dim tgtKeyColumn As Long
    Dim c As Long
    Dim headerKey As String
    Dim wsCheck As Worksheet
    Dim rowCheck As Long
    Dim inTransaction As Boolean
    Dim message As String

    On Error GoTo Failed

    key = FormKey("f_equipment_no")

    If Not LocateEquipment(key, srcWs, srcRow) Then Fail key & " was not found in " & SH_ACTIVE & " or " & SH_SUSP & ". Save it first."

    If srcWs.Name = SH_ACTIVE Then
        newStatus = "SUSPENDED"
        Set tgtWs = ThisWorkbook.Worksheets(SH_SUSP)
    Else
        newStatus = "ACTIVE"
        Set tgtWs = ThisWorkbook.Worksheets(SH_ACTIVE)
    End If

    BackupDatabase

    OpenDB DatabasePath()

    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    RunSQL "UPDATE equipment SET record_status=?, updated_at=CURRENT_TIMESTAMP WHERE equipment_no=?;", Array(newStatus, key)

    RunSQL "COMMIT;"
    inTransaction = False

    'Move the sheet row, matching columns by header name.

    srcHeaderRow = FindHeaderRow(srcWs)
    tgtHeaderRow = FindHeaderRow(tgtWs)

    If srcHeaderRow > 0 And tgtHeaderRow > 0 Then

        Set srcHeaders = HeaderMap(srcWs, srcHeaderRow)
        Set tgtHeaders = HeaderMap(tgtWs, tgtHeaderRow)

        tgtKeyColumn = FindColumn(tgtHeaders, "Equipment No.|Equipment Number")
        tgtRow = tgtWs.Cells(tgtWs.Rows.Count, tgtKeyColumn).End(xlUp).Row + 1
        srcLastColumn = srcWs.Cells(srcHeaderRow, srcWs.Columns.Count).End(xlToLeft).Column

        For c = 1 To srcLastColumn

            headerKey = NormalizeHeader(srcWs.Cells(srcHeaderRow, c).Value2)

            If Len(headerKey) > 0 Then
                If tgtHeaders.Exists(headerKey) Then tgtWs.Cells(tgtRow, CLng(tgtHeaders(headerKey))).Value2 = srcWs.Cells(srcRow, c).Value2
            End If

        Next c

        srcWs.Rows(srcRow).Delete

    End If

    If LocateEquipment(key, wsCheck, rowCheck) Then RunSQL "UPDATE equipment SET source_sheet=?, source_row=? WHERE equipment_no=?;", Array(wsCheck.Name, rowCheck, key)

    CloseDB

    FRange("f_record_status").Value2 = newStatus

    SetStatus "f_status_info", key & " is now " & newStatus & " (row moved to " & tgtWs.Name & ")"
    If Not quiet Then MsgBox key & " is now " & newStatus & "." & vbCrLf & "The row moved from " & srcWs.Name & " to " & tgtWs.Name & ".", vbInformation, "Suspend / Reactivate"
    Exit Sub

Failed:
    message = Err.Description

    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0

    SetStatus "f_status_info", "Suspend failed: " & message
    If Not quiet Then MsgBox message, vbCritical, "Suspend / Reactivate Failed"

End Sub

'==========================================================
' Calibration history: load list
'==========================================================

Public Sub UI_LoadCalibration(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim rows As Collection
    Dim ws As Worksheet
    Dim i As Long
    Dim j As Long
    Dim rowData As Variant

    On Error GoTo Failed

    key = FormKey("c_equipment_no")

    OpenDB DatabasePath()

    Set rows = QueryRows("SELECT calibration_date,calibration_type,next_due_date,calibrated_by,calibration_company,certificate_number,result,remark FROM calibration_history WHERE equipment_no=? ORDER BY calibration_date DESC, calibration_id DESC;", Array(key))

    CloseDB

    Set ws = ThisWorkbook.Worksheets(SH_CAL)
    ws.Range("A19:H" & ws.Rows.Count).Clear

    For j = 0 To 7
        ws.Cells(19, j + 1).Value2 = rows(1)(j)
        ws.Cells(19, j + 1).Font.Bold = True
    Next j

    For i = 2 To rows.Count
        rowData = rows(i)
        For j = 0 To 7
            If Not IsNull(rowData(j)) Then ws.Cells(19 + i - 1, j + 1).Value2 = rowData(j)
        Next j
    Next i

    SetStatus "c_status_info", key & ": " & rows.Count - 1 & " calibration record(s)."
    If Not quiet Then MsgBox key & ": " & rows.Count - 1 & " calibration record(s) loaded.", vbInformation, "Calibration History"
    Exit Sub

Failed:
    CloseDB
    SetStatus "c_status_info", "Load failed: " & Err.Description
    If Not quiet Then MsgBox Err.Description, vbCritical, "Load Failed"

End Sub

'==========================================================
' Calibration history: add record
'==========================================================

Public Sub UI_AddCalibration(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim calType As String
    Dim isFull As Boolean
    Dim calDate As Variant
    Dim nextDue As Variant
    Dim updateFlag As Boolean
    Dim checkRows As Collection
    Dim intervalValue As Variant
    Dim intervalColumn As String
    Dim dateColumn As String
    Dim nextColumn As String
    Dim inTransaction As Boolean
    Dim message As String

    On Error GoTo Failed

    key = FormKey("c_equipment_no")

    calType = UCase$(FormText("c_type"))
    isFull = (calType <> "POINT CHECK" And calType <> "POINT")

    If isFull Then
        calType = "FULL"
        intervalColumn = "full_calibration_interval_months"
        dateColumn = "full_calibration_date"
        nextColumn = "next_full_calibration_date"
    Else
        calType = "POINT CHECK"
        intervalColumn = "point_calibration_interval_months"
        dateColumn = "point_calibration_date"
        nextColumn = "next_point_calibration_date"
    End If

    calDate = ConvertCell(FRange("c_date"), "DATE")
    If IsNull(calDate) Then Fail "Enter a calibration date (a real Excel date or YYYY-MM-DD)."

    nextDue = ConvertCell(FRange("c_next_due"), "DATE")
    updateFlag = (UCase$(FormText("c_update_equipment")) = "YES")

    BackupDatabase

    OpenDB DatabasePath()

    Set checkRows = QueryRows("SELECT " & intervalColumn & " FROM equipment WHERE equipment_no=?;", Array(key))
    If checkRows.Count < 2 Then
        CloseDB
        Fail key & " does not exist in the database. Save it in the Editor first."
    End If

    'Auto next due date: calibration date + interval months.

    If IsNull(nextDue) And updateFlag Then
        intervalValue = checkRows(2)(0)
        If Not IsNull(intervalValue) Then
            If IsNumeric(intervalValue) Then nextDue = Format$(DateAdd("m", CLng(CDbl(intervalValue)), CDate(calDate)), "yyyy-mm-dd")
        End If
    End If

    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    RunSQL "INSERT INTO calibration_history(equipment_no,calibration_type,calibration_date,next_due_date,calibrated_by,calibration_company,certificate_number,result,remark) VALUES(?,?,?,?,?,?,?,?,?);", Array(key, calType, calDate, nextDue, ConvertCell(FRange("c_by"), "TEXT"), ConvertCell(FRange("c_company"), "TEXT"), ConvertCell(FRange("c_cert"), "TEXT"), ConvertCell(FRange("c_result"), "TEXT"), ConvertCell(FRange("c_remark"), "TEXT"))

    If updateFlag Then RunSQL "UPDATE equipment SET " & dateColumn & "=?, " & nextColumn & "=?, updated_at=CURRENT_TIMESTAMP WHERE equipment_no=?;", Array(calDate, nextDue, key)

    RunSQL "COMMIT;"
    inTransaction = False

    CloseDB

    If updateFlag Then WriteBackCalDates key, isFull, calDate, nextDue

    FRange("c_date").ClearContents
    FRange("c_next_due").ClearContents
    FRange("c_cert").ClearContents
    FRange("c_result").ClearContents
    FRange("c_remark").ClearContents

    UI_LoadCalibration True

    SetStatus "c_status_info", "Saved " & calType & " calibration for " & key & " on " & CStr(calDate)
    If Not quiet Then MsgBox "Calibration record saved for " & key & ".", vbInformation, "Calibration"
    Exit Sub

Failed:
    message = Err.Description

    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0

    SetStatus "c_status_info", "Save failed: " & message
    If Not quiet Then MsgBox message, vbCritical, "Calibration Save Failed"

End Sub

Private Sub WriteBackCalDates(ByVal key As String, ByVal isFull As Boolean, ByVal calDate As Variant, ByVal nextDue As Variant)

    Dim ws As Worksheet
    Dim rowNumber As Long
    Dim headers As Object
    Dim col As Long

    If Not LocateEquipment(key, ws, rowNumber) Then Exit Sub

    Set headers = HeaderMap(ws, FindHeaderRow(ws))

    If isFull Then
        col = FindColumn(headers, "Full Cal. Date|Full Calibration Date")
        If col > 0 Then ws.Cells(rowNumber, col).Value2 = calDate
        col = FindColumn(headers, "Next Calibration Date (Full Cal.)|Next Full Calibration Date")
    Else
        col = FindColumn(headers, "Point Cal. Date|Point Calibration Date")
        If col > 0 Then ws.Cells(rowNumber, col).Value2 = calDate
        col = FindColumn(headers, "Next Calibration Date (Point Check)|Next Point Calibration Date")
    End If

    If col > 0 Then
        If IsNull(nextDue) Then
            ws.Cells(rowNumber, col).ClearContents
        Else
            ws.Cells(rowNumber, col).Value2 = nextDue
        End If
    End If

End Sub

'==========================================================
' Calibration due list
'==========================================================

Private Sub EnsureDueView()

    Dim sql As String

    sql = "CREATE VIEW IF NOT EXISTS vw_calibration_due AS SELECT equipment_no,equipment_description,manufacturer,type_model,serial_number,current_condition,current_location,'FULL' AS calibration_type,next_full_calibration_date AS due_date,"
    sql = sql & "CASE WHEN next_full_calibration_date IS NULL THEN 'NO DATE' WHEN date(next_full_calibration_date) < date('now') THEN 'OVERDUE' WHEN date(next_full_calibration_date) <= date('now','+30 days') THEN 'DUE WITHIN 30 DAYS' WHEN date(next_full_calibration_date) <= date('now','+60 days') THEN 'DUE WITHIN 60 DAYS' ELSE 'VALID' END AS due_status"
    sql = sql & " FROM equipment WHERE record_status='ACTIVE' AND next_full_calibration_date IS NOT NULL UNION ALL SELECT equipment_no,equipment_description,manufacturer,type_model,serial_number,current_condition,current_location,'POINT CHECK' AS calibration_type,next_point_calibration_date AS due_date,"
    sql = sql & "CASE WHEN next_point_calibration_date IS NULL THEN 'NO DATE' WHEN date(next_point_calibration_date) < date('now') THEN 'OVERDUE' WHEN date(next_point_calibration_date) <= date('now','+30 days') THEN 'DUE WITHIN 30 DAYS' WHEN date(next_point_calibration_date) <= date('now','+60 days') THEN 'DUE WITHIN 60 DAYS' ELSE 'VALID' END AS due_status"
    sql = sql & " FROM equipment WHERE record_status='ACTIVE' AND next_point_calibration_date IS NOT NULL;"

    RunSQL sql

End Sub

Public Sub UI_ShowDueList(Optional ByVal quiet As Boolean = False)

    Dim rows As Collection
    Dim ws As Worksheet
    Dim i As Long
    Dim j As Long
    Dim rowData As Variant
    Dim header As Variant
    Dim statusCol As Long
    Dim lastRow As Long
    Dim rng As Range
    Dim message As String

    On Error GoTo Failed

    OpenDB DatabasePath()

    EnsureDueView

    Set rows = QueryRows("SELECT * FROM vw_calibration_due ORDER BY due_date;")

    CloseDB

    Set ws = GetSheet(SH_DUE)
    ws.Cells.Clear
    ws.Cells.FormatConditions.Delete

    header = rows(1)
    statusCol = 0

    For j = 0 To UBound(header)
        ws.Cells(1, j + 1).Value2 = header(j)
        If LCase$(CStr(header(j))) = "due_status" Then statusCol = j + 1
    Next j

    For i = 2 To rows.Count
        rowData = rows(i)
        For j = 0 To UBound(header)
            If Not IsNull(rowData(j)) Then ws.Cells(i, j + 1).Value2 = rowData(j)
        Next j
    Next i

    lastRow = rows.Count

    ws.Rows(1).Font.Bold = True
    If lastRow > 1 Then ws.Range(ws.Cells(1, 1), ws.Cells(lastRow, UBound(header) + 1)).AutoFilter

    If statusCol > 0 And lastRow > 1 Then

        Set rng = ws.Range(ws.Cells(2, statusCol), ws.Cells(lastRow, statusCol))

        With rng.FormatConditions.Add(Type:=xlTextString, String:="OVERDUE", TextOperator:=xlContains)
            .Interior.Color = RGB(255, 199, 206)
            .Font.Color = RGB(156, 0, 6)
            .StopIfTrue = True
        End With

        With rng.FormatConditions.Add(Type:=xlTextString, String:="30 DAYS", TextOperator:=xlContains)
            .Interior.Color = RGB(255, 235, 156)
            .Font.Color = RGB(156, 101, 0)
        End With

        With rng.FormatConditions.Add(Type:=xlTextString, String:="60 DAYS", TextOperator:=xlContains)
            .Interior.Color = RGB(198, 239, 206)
            .Font.Color = RGB(0, 97, 0)
        End With

    End If

    ws.UsedRange.Columns.AutoFit
    ws.Activate

    If Not quiet Then MsgBox "Due list ready: " & rows.Count - 1 & " row(s)." & vbCrLf & "Red = overdue, yellow = due within 30 days, green = due within 60 days.", vbInformation, "Calibration Due List"
    Exit Sub

Failed:
    CloseDB
    If Not quiet Then MsgBox Err.Description, vbCritical, "Due List Failed"

End Sub

'==========================================================
' Dashboard statistics
'==========================================================

Public Sub UI_RefreshDashboard(Optional ByVal quiet As Boolean = False)

    Dim message As String

    On Error GoTo Failed

    OpenDB DatabasePath()

    EnsureDueView

    FRange("s_total").Value2 = ScalarLong("SELECT COUNT(*) FROM equipment;")
    FRange("s_active").Value2 = ScalarLong("SELECT COUNT(*) FROM equipment WHERE record_status='ACTIVE';")
    FRange("s_suspended").Value2 = ScalarLong("SELECT COUNT(*) FROM equipment WHERE record_status='SUSPENDED';")
    FRange("s_overdue").Value2 = ScalarLong("SELECT COUNT(*) FROM vw_calibration_due WHERE due_status='OVERDUE';")

    On Error Resume Next
    FRange("s_projects").Value2 = ScalarLong("SELECT COUNT(*) FROM project WHERE record_status='ACTIVE';")
    FRange("s_raw_files").Value2 = ScalarLong("SELECT COUNT(*) FROM raw_file WHERE import_status <> 'DELETED';")
    On Error GoTo Failed

    FRange("s_refresh").Value2 = Format$(Now, "yyyy-mm-dd hh:nn:ss")

    CloseDB
    Exit Sub

Failed:
    CloseDB
    If Not quiet Then MsgBox Err.Description, vbCritical, "Refresh Failed"

End Sub

Private Function ScalarLong(ByVal sql As String) As Long

    Dim rows As Collection

    Set rows = QueryRows(sql)

    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then ScalarLong = CLng(Val(CStr(rows(2)(0))))
    End If

End Function

'==========================================================
' Self test
'
' Creates EM-EQ-TEST01, exercises save / edit / suspend /
' reactivate / calibration, verifies every step, then
' removes the test record from the database and the sheets.
'==========================================================

Public Sub UI_SelfTest(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim ws As Worksheet
    Dim r As Long
    Dim rows As Collection
    Dim headers As Object
    Dim col As Long
    Dim report As String

    On Error GoTo Failed

    key = "EM-EQ-TEST01"

    UI_Setup True

    '1. Create through the form.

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
    Set rows = QueryRows("SELECT equipment_description,record_status FROM equipment WHERE equipment_no=?;", Array(key))
    Check (rows.Count = 2), "STEP1 equipment was not inserted"
    Check (CStr(rows(2)(0)) = "Self test instrument"), "STEP1 description mismatch"
    Check (CStr(rows(2)(1)) = "ACTIVE"), "STEP1 status mismatch"
    Set rows = QueryRows("SELECT calibration_requirement FROM calibration_requirement WHERE equipment_no=? AND requirement_sequence=1;", Array(key))
    Check (rows.Count = 2), "STEP1 requirement was not inserted"
    CloseDB

    Check LocateEquipment(key, ws, r), "STEP1 row was not appended to a sheet"
    Check (ws.Name = SH_ACTIVE), "STEP1 row should be in " & SH_ACTIVE
    Set headers = HeaderMap(ws, FindHeaderRow(ws))
    col = FindColumn(headers, "Remark|Remarks")
    Check (col > 0), "STEP1 remark column not found in sheet"
    Check (CStr(ws.Cells(r, col).Value2) = "created by UI_SelfTest"), "STEP1 sheet write-back mismatch"

    '2. Edit round trip.

    FRange("f_remark").Value2 = "edited by UI_SelfTest"
    UI_SaveEquipment True

    Set headers = HeaderMap(ws, FindHeaderRow(ws))
    col = FindColumn(headers, "Remark|Remarks")
    Check (CStr(ws.Cells(r, col).Value2) = "edited by UI_SelfTest"), "STEP2 sheet row was not updated"

    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT remark FROM equipment WHERE equipment_no=?;", Array(key))
    Check (CStr(rows(2)(0)) = "edited by UI_SelfTest"), "STEP2 database was not updated"
    CloseDB

    '3. Suspend, then reactivate.

    UI_ToggleSuspend True
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT record_status FROM equipment WHERE equipment_no=?;", Array(key))
    Check (CStr(rows(2)(0)) = "SUSPENDED"), "STEP3 status should be SUSPENDED"
    CloseDB
    Check LocateEquipment(key, ws, r), "STEP3 row not found after suspend"
    Check (ws.Name = SH_SUSP), "STEP3 row should move to " & SH_SUSP

    UI_ToggleSuspend True
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT record_status FROM equipment WHERE equipment_no=?;", Array(key))
    Check (CStr(rows(2)(0)) = "ACTIVE"), "STEP3 status should be ACTIVE again"
    CloseDB
    Check LocateEquipment(key, ws, r), "STEP3 row not found after reactivate"
    Check (ws.Name = SH_ACTIVE), "STEP3 row should move back to " & SH_ACTIVE

    '4. Calibration record with date auto-calculation.

    FRange("c_equipment_no").Value2 = key
    FRange("c_type").Value2 = "FULL"
    FRange("c_date").Value2 = "2026-01-15"
    FRange("c_by").Value2 = "SelfTest"
    FRange("c_update_equipment").Value2 = "YES"

    UI_AddCalibration True

    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT COUNT(*) FROM calibration_history WHERE equipment_no=?;", Array(key))
    Check (ScalarFromRows(rows) = 1), "STEP4 calibration history row missing"
    Set rows = QueryRows("SELECT full_calibration_date,next_full_calibration_date FROM equipment WHERE equipment_no=?;", Array(key))
    Check (CStr(rows(2)(0)) = "2026-01-15"), "STEP4 full calibration date mismatch: " & CStr(rows(2)(0))
    Check (CStr(rows(2)(1)) = "2027-01-15"), "STEP4 next due date mismatch: " & CStr(rows(2)(1))
    CloseDB

    '5. Cleanup: remove the test record everywhere.

    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    RunSQL "DELETE FROM calibration_history WHERE equipment_no=?;", Array(key)
    RunSQL "DELETE FROM calibration_requirement WHERE equipment_no=?;", Array(key)
    RunSQL "DELETE FROM equipment_excel_raw WHERE equipment_no=?;", Array(key)
    RunSQL "DELETE FROM equipment WHERE equipment_no=?;", Array(key)
    RunSQL "COMMIT;"
    CloseDB

    If LocateEquipment(key, ws, r) Then ws.Rows(r).Delete

    UI_ClearForm True
    FRange("c_equipment_no").ClearContents

    report = "UI_SelfTest PASSED. All 5 steps verified and the test record was removed."
    SetStatus "f_status_info", report
    If Not quiet Then MsgBox report, vbInformation, "Self Test"
    Exit Sub

Failed:
    On Error Resume Next
    RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0

    report = "UI_SelfTest FAILED: " & Err.Description
    SetStatus "f_status_info", report
    If Not quiet Then MsgBox report, vbCritical, "Self Test"

End Sub

Private Sub Check(ByVal condition As Boolean, ByVal message As String)

    If Not condition Then Fail message

End Sub

Private Function ScalarFromRows(ByVal rows As Collection) As Long

    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then ScalarFromRows = CLng(Val(CStr(rows(2)(0))))
    End If

End Function









