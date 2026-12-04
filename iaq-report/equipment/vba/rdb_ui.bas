Attribute VB_Name = "rdb_ui"
Option Explicit

'==========================================================
' IAQ system RAW sheet (master-detail + time-series preview)
' Uses existing raw_file registry (no raw_logger_* migration).
' Preview loads from original_path when present (Variant array).
' Windows x64 + Excel VBA7 64-bit ONLY
' No line-continuation characters are used.
'==========================================================

Private Const SH_RAW As String = "RAW"
Private Const LIST_HEADER As Long = 5
Private Const LIST_FIRST As Long = 6
Private Const DETAIL_COL As Long = 8
Private Const PREVIEW_HEADER As Long = 19

Public Sub RawUI_Setup(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set ws = RGetSheet(SH_RAW)
    ws.Cells.Clear
    RDeleteButtons ws
    ws.Cells.Font.Name = "Segoe UI"
    ws.Cells.Font.Size = 10
    ws.Tab.Color = RGB(71, 85, 105)

    ws.Range("A1").Value2 = "RAW"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "Logger file registry + time-series preview. Isolation blank rows 17-18 keep preview selectable."

    ws.Range("A3").Value2 = "Project No."
    RDefineName "r_filter_project", ws.Range("B3")
    With ws.Range("B3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="=_SYS_STATE!$E$9:$E$500"
    End With
    ws.Range("C3").Value2 = "Equipment No."
    RDefineName "r_filter_equipment", ws.Range("D3")
    With ws.Range("D3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="=_SYS_STATE!$A$9:$A$500"
    End With
    ws.Range("E3").Value2 = "From"
    RDefineName "r_filter_from", ws.Range("F3")
    ws.Range("G3").Value2 = "To"
    RDefineName "r_filter_to", ws.Range("H3")
    RDefineName "r_status_info", ws.Range("J3")
    ws.Range("J3").Value2 = "Ready."

    RMakeButton ws, ws.Range("A4"), "Import Logger File", "RawUI_ImportFiles"
    RMakeButton ws, ws.Range("C4"), "Apply Filter", "RawUI_ApplyFilter"
    RMakeButton ws, ws.Range("E4"), "Reset", "RawUI_ResetFilter"
    RMakeButton ws, ws.Range("G4"), "Load Selected", "RawUI_LoadSelected"
    RMakeButton ws, ws.Range("I4"), "Save changes", "RawUI_Save"
    RMakeButton ws, ws.Range("K4"), "Delete row", "RawUI_Delete"
    RMakeButton ws, ws.Range("M4"), "Home", "UI_OpenHome"

    ws.Cells(LIST_HEADER, 2).Value2 = "Run / File ID"
    ws.Cells(LIST_HEADER, 3).Value2 = "Project"
    ws.Cells(LIST_HEADER, 4).Value2 = "Equipment"
    ws.Cells(LIST_HEADER, 5).Value2 = "Logging date"
    ws.Cells(LIST_HEADER, 6).Value2 = "Rows / Status"
    ws.Range(ws.Cells(LIST_HEADER, 2), ws.Cells(LIST_HEADER, 6)).Font.Bold = True

    ws.Cells(5, DETAIL_COL).Value2 = "File detail"
    ws.Cells(5, DETAIL_COL).Font.Bold = True
    ws.Cells(5, DETAIL_COL).Font.Size = 12

    ws.Cells(6, DETAIL_COL).Value2 = "RAW File ID"
    RDefineName "r_raw_file_id", ws.Cells(6, DETAIL_COL + 1)
    ws.Cells(7, DETAIL_COL).Value2 = "File name"
    RDefineName "r_file_name", ws.Cells(7, DETAIL_COL + 1)
    ws.Cells(8, DETAIL_COL).Value2 = "Original path"
    RDefineName "r_original_path", ws.Cells(8, DETAIL_COL + 1)
    ws.Cells(9, DETAIL_COL).Value2 = "Equipment short ID"
    RDefineName "r_equipment_short_id", ws.Cells(9, DETAIL_COL + 1)
    ws.Cells(10, DETAIL_COL).Value2 = "Equipment No."
    RDefineName "r_equipment_no", ws.Cells(10, DETAIL_COL + 1)
    With ws.Cells(10, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="=_SYS_STATE!$A$9:$A$500"
    End With
    ws.Cells(11, DETAIL_COL).Value2 = "Logging date"
    RDefineName "r_logging_date", ws.Cells(11, DETAIL_COL + 1)
    ws.Cells(12, DETAIL_COL).Value2 = "Parameter"
    RDefineName "r_parameter", ws.Cells(12, DETAIL_COL + 1)
    With ws.Cells(12, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="PM10,CO2,TVOC,O3,HCHO,NO2,Rn,H2S"
    End With
    ws.Cells(13, DETAIL_COL).Value2 = "Format family"
    RDefineName "r_format_family", ws.Cells(13, DETAIL_COL + 1)
    ws.Cells(14, DETAIL_COL).Value2 = "Project ID"
    RDefineName "r_project_id", ws.Cells(14, DETAIL_COL + 1)
    ws.Cells(15, DETAIL_COL).Value2 = "Import status"
    RDefineName "r_import_status", ws.Cells(15, DETAIL_COL + 1)
    With ws.Cells(15, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="REGISTERED,PARSED,FAILED,DELETED"
    End With
    ws.Cells(15, DETAIL_COL + 1).Value2 = "REGISTERED"
    ws.Cells(16, DETAIL_COL).Value2 = "Parse notes"
    RDefineName "r_parse_notes", ws.Cells(16, DETAIL_COL + 1)
    ws.Cells(6, DETAIL_COL + 2).Value2 = "Notes"
    RDefineName "r_notes", ws.Cells(6, DETAIL_COL + 3)
    ws.Cells(7, DETAIL_COL + 2).Value2 = "File size"
    RDefineName "r_file_size", ws.Cells(7, DETAIL_COL + 3)
    ws.Cells(8, DETAIL_COL + 2).Value2 = "SHA256"
    RDefineName "r_file_sha256", ws.Cells(8, DETAIL_COL + 3)

    RMakeButton ws, ws.Range("H12"), "Load Time-Series Preview", "RawUI_LoadPreview"
    RMakeButton ws, ws.Range("J12"), "Copy Series", "RawUI_CopySeries"
    RMakeButton ws, ws.Range("H13"), "Clear form", "RawUI_Clear"

    ' Isolation blank rows 17-18 (must stay empty for independent CurrentRegion)
    ws.Rows("17:18").ClearContents

    ws.Cells(PREVIEW_HEADER, 1).Value2 = "Time-series preview"
    ws.Cells(PREVIEW_HEADER, 1).Font.Bold = True
    RDefineName "r_preview_anchor", ws.Cells(PREVIEW_HEADER + 1, 1)

    ws.Columns("B").ColumnWidth = 12
    ws.Columns("C").ColumnWidth = 16
    ws.Columns("D").ColumnWidth = 16
    ws.Columns("E").ColumnWidth = 12
    ws.Columns("F").ColumnWidth = 14
    ws.Columns("H").ColumnWidth = 20
    ws.Columns("I").ColumnWidth = 40
    ws.Columns("J").ColumnWidth = 14
    ws.Columns("K").ColumnWidth = 28

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    On Error Resume Next
    RawUI_ApplyFilter True
    On Error GoTo 0

    If Not quiet Then MsgBox "RAW sheet ready.", vbInformation, "RAW UI Setup"

End Sub

Public Sub RawUI_OpenRAW()
    ThisWorkbook.Worksheets(SH_RAW).Activate
End Sub

Public Sub RawUI_OpenHome()
    RawUI_OpenRAW
End Sub

Public Sub RawUI_OpenEditor()
    RawUI_OpenRAW
    On Error Resume Next
    RRange("r_raw_file_id").Select
    On Error GoTo 0
End Sub

Public Sub RawUI_OpenSearch()
    RawUI_OpenRAW
End Sub

Public Sub RawUI_ResetFilter(Optional ByVal quiet As Boolean = False)
    On Error Resume Next
    RRange("r_filter_project").ClearContents
    RRange("r_filter_equipment").ClearContents
    RRange("r_filter_from").ClearContents
    RRange("r_filter_to").ClearContents
    On Error GoTo 0
    RawUI_ApplyFilter quiet
End Sub

Public Sub RawUI_ApplyFilter(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim sql As String
    Dim rows As Collection
    Dim values As Variant
    Dim r As Long
    Dim c As Long
    Dim message As String
    Dim bindValues As Collection
    Dim args() As Variant
    Dim i As Long
    Dim projectKey As String
    Dim equip As String
    Dim dateFrom As String
    Dim dateTo As String

    On Error GoTo Failed
    Set ws = ThisWorkbook.Worksheets(SH_RAW)
    projectKey = Trim$(RFormText("r_filter_project"))
    equip = Trim$(RFormText("r_filter_equipment"))
    dateFrom = Trim$(RFormText("r_filter_from"))
    dateTo = Trim$(RFormText("r_filter_to"))

    sql = "SELECT r.raw_file_id,IFNULL(p.project_key,''),IFNULL(r.equipment_no,r.equipment_short_id),r.logging_date,IFNULL(CAST(r.row_count AS TEXT),r.import_status) FROM raw_file r LEFT JOIN project p ON p.project_id=r.project_id WHERE r.import_status <> 'DELETED'"
    Set bindValues = New Collection
    If Len(projectKey) > 0 Then
        sql = sql & " AND IFNULL(p.project_key,'') = ?"
        bindValues.Add projectKey
    End If
    If Len(equip) > 0 Then
        sql = sql & " AND (IFNULL(r.equipment_no,'') = ? OR IFNULL(r.equipment_short_id,'') = ?)"
        bindValues.Add equip
        bindValues.Add Replace(equip, "EM-EQ-", "")
    End If
    If Len(dateFrom) > 0 Then
        sql = sql & " AND IFNULL(r.logging_date,'') >= ?"
        bindValues.Add dateFrom
    End If
    If Len(dateTo) > 0 Then
        sql = sql & " AND IFNULL(r.logging_date,'') <= ?"
        bindValues.Add dateTo
    End If
    sql = sql & " ORDER BY r.logging_date DESC, r.raw_file_id DESC LIMIT 500;"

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

    ws.Range(ws.Cells(LIST_FIRST, 2), ws.Cells(16, 6)).ClearContents
    For r = 2 To rows.Count
        If LIST_FIRST + r - 2 > 16 Then Exit For
        values = rows(r)
        For c = 0 To UBound(values)
            If Not IsNull(values(c)) Then ws.Cells(LIST_FIRST + r - 2, c + 2).Value2 = values(c)
        Next c
    Next r
    RSetStatus "r_status_info", "Listed " & (rows.Count - 1) & " RAW file(s)."
    If Not quiet Then MsgBox "Listed " & (rows.Count - 1) & " RAW file(s).", vbInformation, "RAW"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Filter Failed"
End Sub

Public Sub RawUI_Search(Optional ByVal quiet As Boolean = False)
    RawUI_ApplyFilter quiet
End Sub

Public Sub RawUI_LoadSelected(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim rawId As String
    Dim r As Long
    Set ws = ThisWorkbook.Worksheets(SH_RAW)
    r = ActiveCell.Row
    If r < LIST_FIRST Or r > 16 Then Exit Sub
    rawId = Trim$(CStr(ws.Cells(r, 2).Value2))
    If Len(rawId) = 0 Then Exit Sub
    RRange("r_raw_file_id").Value2 = rawId
    RawUI_Load quiet
End Sub

Public Sub RawUI_SheetSelectionChange(ByVal Sh As Object, ByVal Target As Range)
    Dim rawId As String
    If Sh Is Nothing Then Exit Sub
    If StrComp(Sh.Name, SH_RAW, vbTextCompare) <> 0 Then Exit Sub
    If Target.Rows.Count > 1 Or Target.Columns.Count > 1 Then Exit Sub
    If Target.Row < LIST_FIRST Or Target.Row > 16 Then Exit Sub
    If Target.Column < 2 Or Target.Column > 6 Then Exit Sub
    rawId = Trim$(CStr(Sh.Cells(Target.Row, 2).Value2))
    If Len(rawId) = 0 Then Exit Sub
    If StrComp(rawId, RFormText("r_raw_file_id"), vbTextCompare) = 0 Then Exit Sub
    On Error Resume Next
    RRange("r_raw_file_id").Value2 = rawId
    RawUI_Load True
    On Error GoTo 0
End Sub

Public Sub RawUI_Clear(Optional ByVal quiet As Boolean = False)
    On Error Resume Next
    RRange("r_raw_file_id").ClearContents
    RRange("r_file_name").ClearContents
    RRange("r_original_path").ClearContents
    RRange("r_equipment_short_id").ClearContents
    RRange("r_equipment_no").ClearContents
    RRange("r_logging_date").ClearContents
    RRange("r_parameter").ClearContents
    RRange("r_format_family").ClearContents
    RRange("r_project_id").ClearContents
    RRange("r_import_status").Value2 = "REGISTERED"
    RRange("r_parse_notes").ClearContents
    RRange("r_notes").ClearContents
    RRange("r_file_size").ClearContents
    RRange("r_file_sha256").ClearContents
    On Error GoTo 0
    RSetStatus "r_status_info", "Form cleared."
End Sub

Public Sub RawUI_New(Optional ByVal quiet As Boolean = False)
    RawUI_Clear True
    RSetStatus "r_status_info", "Prefer Import Logger File for new rows."
End Sub

Public Sub RawUI_ImportFiles(Optional ByVal quiet As Boolean = False)
    Dim dialog As FileDialog
    Dim i As Long
    Dim path As String
    Dim imported As Long
    Dim failed As Long
    Dim message As String
    Dim inTransaction As Boolean
    Dim fileName As String
    Dim shortId As String
    Dim loggingDate As String
    Dim parameter As String
    Dim formatFamily As String
    Dim equipmentNo As String
    Dim parseNotes As String
    Dim fileSize As Long
    Dim parsedOk As Boolean

    On Error GoTo Failed
    Set dialog = Application.FileDialog(msoFileDialogFilePicker)
    dialog.AllowMultiSelect = True
    dialog.Title = "Select downloaded instrument RAW file(s)"
    dialog.Filters.Clear
    dialog.Filters.Add "Instrument files", "*.csv;*.txt;*.xls;*.tsv;*.*"
    If dialog.Show <> -1 Then Exit Sub

    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    For i = 1 To dialog.SelectedItems.Count
        path = CStr(dialog.SelectedItems(i))
        fileName = Mid$(path, InStrRev(path, "\") + 1)
        shortId = ""
        loggingDate = ""
        parseNotes = ""
        parsedOk = ParseRawFileName(fileName, shortId, loggingDate)
        If Not parsedOk Then
            parseNotes = "Filename did not match [EM-EQ-]xxx-xx-<logging date>."
            failed = failed + 1
        End If
        parameter = GuessParameterFromPath(path)
        formatFamily = GuessFormatFamily(parameter, path)
        equipmentNo = ""
        If Len(shortId) > 0 Then equipmentNo = ShortIdToEquipmentNo(shortId)
        On Error Resume Next
        fileSize = FileLen(path)
        If Err.Number <> 0 Then fileSize = 0: Err.Clear
        On Error GoTo Failed
        RunSQL "INSERT INTO raw_file(file_name,original_path,equipment_short_id,equipment_no,logging_date,parameter,format_family,file_size,import_status,parse_notes,imported_by,imported_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,datetime('now'),datetime('now')) ON CONFLICT(file_name,logging_date,equipment_short_id) DO UPDATE SET original_path=excluded.original_path,equipment_no=excluded.equipment_no,parameter=excluded.parameter,format_family=excluded.format_family,file_size=excluded.file_size,import_status=excluded.import_status,parse_notes=excluded.parse_notes,imported_by=excluded.imported_by,imported_at=datetime('now'),updated_at=datetime('now');", Array(fileName, path, NullIfBlank(shortId), NullIfBlank(equipmentNo), NullIfBlank(loggingDate), NullIfBlank(parameter), NullIfBlank(formatFamily), fileSize, "REGISTERED", NullIfBlank(parseNotes), Environ$("Username"))
        imported = imported + 1
    Next i
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB
    RawUI_ApplyFilter True
    message = "Imported/updated: " & imported & vbCrLf & "Filename parse warnings: " & failed
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbInformation, "RAW Import"
    Exit Sub
Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Import Failed"
End Sub

Public Sub RawUI_Load(Optional ByVal quiet As Boolean = False)
    Dim rawId As Long
    Dim rows As Collection
    Dim headers As Variant
    Dim values As Variant
    Dim message As String
    On Error GoTo Failed
    rawId = CLng(Val(RFormText("r_raw_file_id")))
    If rawId <= 0 Then Fail "Enter a RAW File ID first."
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT * FROM raw_file WHERE raw_file_id = ?;", Array(rawId))
    CloseDB
    If rows.Count < 2 Then Fail "RAW file not found: " & rawId
    headers = rows(1)
    values = rows(2)
    RRange("r_file_name").Value2 = RLookup(headers, values, "file_name")
    RRange("r_original_path").Value2 = RLookup(headers, values, "original_path")
    RRange("r_equipment_short_id").Value2 = RLookup(headers, values, "equipment_short_id")
    RRange("r_equipment_no").Value2 = RLookup(headers, values, "equipment_no")
    RRange("r_logging_date").Value2 = RLookup(headers, values, "logging_date")
    RRange("r_parameter").Value2 = RLookup(headers, values, "parameter")
    RRange("r_format_family").Value2 = RLookup(headers, values, "format_family")
    RRange("r_project_id").Value2 = RLookup(headers, values, "project_id")
    RRange("r_import_status").Value2 = RLookup(headers, values, "import_status")
    RRange("r_parse_notes").Value2 = RLookup(headers, values, "parse_notes")
    RRange("r_notes").Value2 = RLookup(headers, values, "notes")
    RRange("r_file_size").Value2 = RLookup(headers, values, "file_size")
    RRange("r_file_sha256").Value2 = RLookup(headers, values, "file_sha256")
    On Error Resume Next
    ThisWorkbook.Names("sys_selected_raw").RefersToRange.Value2 = rawId
    On Error GoTo 0
    RSetStatus "r_status_info", "Loaded RAW File ID " & rawId & "."
    If Not quiet Then MsgBox "Loaded RAW File ID " & rawId, vbInformation, "RAW Load"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Load Failed"
End Sub

Public Sub RawUI_Save(Optional ByVal quiet As Boolean = False)
    Dim rawId As Long
    Dim message As String
    Dim inTransaction As Boolean
    Dim projectId As Variant
    On Error GoTo Failed
    rawId = CLng(Val(RFormText("r_raw_file_id")))
    If rawId <= 0 Then Fail "Enter a RAW File ID first."
    If Len(Trim$(RFormText("r_project_id"))) = 0 Then
        projectId = Null
    Else
        projectId = CLng(Val(RFormText("r_project_id")))
    End If
    OpenDB DatabasePath()
    If Not RawFileExists(rawId) Then
        CloseDB
        Fail "RAW file not found: " & rawId
    End If
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    RunSQL "UPDATE raw_file SET file_name=?,original_path=?,equipment_short_id=?,equipment_no=?,logging_date=?,parameter=?,format_family=?,project_id=?,import_status=?,parse_notes=?,notes=?,updated_at=datetime('now') WHERE raw_file_id=?;", Array(NullIfBlank(RFormText("r_file_name")), NullIfBlank(RFormText("r_original_path")), NullIfBlank(RFormText("r_equipment_short_id")), NullIfBlank(RFormText("r_equipment_no")), NullIfBlank(RFormText("r_logging_date")), NullIfBlank(RFormText("r_parameter")), NullIfBlank(RFormText("r_format_family")), projectId, NullIfBlank(RFormText("r_import_status")), NullIfBlank(RFormText("r_parse_notes")), NullIfBlank(RFormText("r_notes")), rawId)
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB
    RawUI_ApplyFilter True
    RSetStatus "r_status_info", "Saved RAW File ID " & rawId & "."
    If Not quiet Then MsgBox "RAW row saved.", vbInformation, "RAW Save"
    Exit Sub
Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Save Failed"
End Sub

Public Sub RawUI_Delete(Optional ByVal quiet As Boolean = False)
    Dim rawId As Long
    Dim message As String
    Dim inTransaction As Boolean
    On Error GoTo Failed
    rawId = CLng(Val(RFormText("r_raw_file_id")))
    If rawId <= 0 Then Fail "Enter a RAW File ID first."
    If MsgBox("Delete RAW registry row ID " & rawId & "?" & vbCrLf & "Disk file is not deleted.", vbYesNo + vbExclamation, "Confirm") <> vbYes Then Exit Sub
    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    RunSQL "DELETE FROM raw_file WHERE raw_file_id = ?;", Array(rawId)
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB
    RawUI_Clear True
    RawUI_ApplyFilter True
    RSetStatus "r_status_info", "Deleted RAW File ID " & rawId & "."
    If Not quiet Then MsgBox "Deleted RAW File ID " & rawId, vbInformation, "RAW Delete"
    Exit Sub
Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Delete Failed"
End Sub

Public Sub RawUI_LoadPreview(Optional ByVal quiet As Boolean = False)
    Dim path As String
    Dim ws As Worksheet
    Dim anchor As Range
    Dim dataArr As Variant
    Dim nRows As Long
    Dim nCols As Long
    Dim message As String
    Dim fso As Object
    Dim ts As Object
    Dim lines As Collection
    Dim lineText As String
    Dim parts As Variant
    Dim i As Long
    Dim j As Long
    Dim maxCols As Long
    Dim delim As String

    On Error GoTo Failed
    path = Trim$(RFormText("r_original_path"))
    If Len(path) = 0 Then Fail "No original_path on this RAW row. Import a file first."
    If Len(Dir$(path)) = 0 Then Fail "File not found:" & vbCrLf & path

    Set fso = CreateObject("Scripting.FileSystemObject")
    Set ts = fso.OpenTextFile(path, 1, False, -2)
    Set lines = New Collection
    maxCols = 1
    Do While Not ts.AtEndOfStream
        lineText = ts.ReadLine
        lines.Add lineText
        If InStr(lineText, vbTab) > 0 Then
            delim = vbTab
        ElseIf InStr(lineText, ",") > 0 Then
            delim = ","
        Else
            delim = vbTab
        End If
        parts = Split(lineText, delim)
        If UBound(parts) + 1 > maxCols Then maxCols = UBound(parts) + 1
        If lines.Count >= 5000 Then Exit Do
    Loop
    ts.Close

    nRows = lines.Count
    nCols = maxCols
    If nRows = 0 Then Fail "File has no readable lines."

    ReDim dataArr(1 To nRows, 1 To nCols)
    For i = 1 To nRows
        lineText = CStr(lines(i))
        If InStr(lineText, vbTab) > 0 Then
            delim = vbTab
        ElseIf InStr(lineText, ",") > 0 Then
            delim = ","
        Else
            delim = vbTab
        End If
        parts = Split(lineText, delim)
        For j = 0 To UBound(parts)
            dataArr(i, j + 1) = parts(j)
        Next j
    Next i

    Set ws = ThisWorkbook.Worksheets(SH_RAW)
    ws.Rows("17:18").ClearContents
    Set anchor = RRange("r_preview_anchor")
    ws.Range(anchor, anchor.Offset(5000, 40)).ClearContents
    anchor.Resize(nRows, nCols).Value2 = dataArr

    OpenDB DatabasePath()
    RunSQL "UPDATE raw_file SET row_count=?, import_status=CASE WHEN import_status='DELETED' THEN import_status ELSE 'PARSED' END, updated_at=datetime('now') WHERE raw_file_id=?;", Array(nRows, CLng(Val(RFormText("r_raw_file_id"))))
    CloseDB

    RSetStatus "r_status_info", "Preview loaded: " & nRows & " x " & nCols & " (array dump)."
    If Not quiet Then MsgBox "Preview loaded: " & nRows & " rows.", vbInformation, "RAW Preview"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    RSetStatus "r_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Preview Failed"
End Sub

Public Sub RawUI_CopySeries(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim anchor As Range
    Dim lastRow As Long
    Dim lastCol As Long
    Dim rng As Range
    On Error GoTo Failed
    Set ws = ThisWorkbook.Worksheets(SH_RAW)
    ws.Rows("17:18").ClearContents
    Set anchor = RRange("r_preview_anchor")
    If Len(Trim$(CStr(anchor.Value2 & ""))) = 0 Then Fail "Load Time-Series Preview first."
    lastRow = anchor.End(xlDown).Row
    If lastRow < anchor.Row Then lastRow = anchor.Row
    If lastRow > anchor.Row + 5000 Then lastRow = anchor.Row + 5000
    lastCol = anchor.End(xlToRight).Column
    If lastCol < anchor.Column Then lastCol = anchor.Column
    Set rng = ws.Range(anchor, ws.Cells(lastRow, lastCol))
    rng.Copy
    RSetStatus "r_status_info", "Copied series " & rng.Address(False, False) & " to clipboard."
    If Not quiet Then MsgBox "Copied preview block to clipboard." & vbCrLf & rng.Address(False, False), vbInformation, "Copy Series"
    Exit Sub
Failed:
    If Not quiet Then MsgBox Err.Description, vbCritical, "Copy Series Failed"
End Sub

Public Sub RawUI_RefreshHome(Optional ByVal quiet As Boolean = False)
    RawUI_ApplyFilter quiet
End Sub

Private Function RGetSheet(ByVal sheetName As String) As Worksheet
    On Error Resume Next
    Set RGetSheet = ThisWorkbook.Worksheets(sheetName)
    On Error GoTo 0
    If RGetSheet Is Nothing Then
        Set RGetSheet = ThisWorkbook.Worksheets.Add(After:=ThisWorkbook.Worksheets(ThisWorkbook.Worksheets.Count))
        RGetSheet.Name = sheetName
    End If
End Function

Private Sub RDefineName(ByVal nm As String, ByVal target As Range)
    On Error Resume Next
    ThisWorkbook.Names(nm).Delete
    On Error GoTo 0
    ThisWorkbook.Names.Add Name:=nm, RefersTo:="=" & target.Address(External:=True)
End Sub

Private Sub RMakeButton(ByVal ws As Worksheet, ByVal anchor As Range, ByVal caption As String, ByVal macroName As String)
    Dim btn As Button
    Set btn = ws.Buttons.Add(anchor.Left, anchor.Top, 150, 26)
    btn.Caption = caption
    btn.OnAction = macroName
    btn.Font.Size = 10
End Sub

Private Sub RDeleteButtons(ByVal ws As Worksheet)
    Dim btn As Button
    For Each btn In ws.Buttons
        btn.Delete
    Next btn
End Sub

Private Function RRange(ByVal nm As String) As Range
    Set RRange = ThisWorkbook.Names(nm).RefersToRange
End Function

Private Function RFormText(ByVal nm As String) As String
    Dim value As Variant
    On Error Resume Next
    value = RRange(nm).Value2
    On Error GoTo 0
    If IsError(value) Or IsEmpty(value) Or IsNull(value) Then Exit Function
    RFormText = Trim$(CStr(value))
End Function

Private Sub RSetStatus(ByVal nm As String, ByVal message As String)
    On Error Resume Next
    RRange(nm).Value2 = message
    On Error GoTo 0
End Sub

Private Function RLookup(ByVal headers As Variant, ByVal values As Variant, ByVal columnName As String) As Variant
    Dim i As Long
    For i = 0 To UBound(headers)
        If StrComp(CStr(headers(i)), columnName, vbTextCompare) = 0 Then
            RLookup = values(i)
            Exit Function
        End If
    Next i
End Function

Private Function NullIfBlank(ByVal text As String) As Variant
    If Len(Trim$(text)) = 0 Then
        NullIfBlank = Null
    Else
        NullIfBlank = text
    End If
End Function
