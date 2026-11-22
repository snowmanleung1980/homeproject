Attribute VB_Name = "rdb_ui"
Option Explicit

'==========================================================
' RAW data management UI (aligned with equipment UI style)
' Windows x64 + Excel VBA7 64-bit ONLY
'
' Phase 1 shell:
'   select downloaded instrument file(s) -> register in IAQ.db
'   modify / delete / search metadata rows
'   parse filename [EM-EQ-]xxx-xx-<logging date> when possible
'
' Requires: edb.bas, rdb.bas, sqlite3.dll beside workbook
' Sheets: RAW_Home, RAW_Editor, RAW_Search
'
' Public macros:
'   RawUI_Setup, RawUI_OpenHome, RawUI_OpenEditor, RawUI_OpenSearch
'   RawUI_ImportFiles, RawUI_Load, RawUI_Save, RawUI_Delete
'   RawUI_Clear, RawUI_New, RawUI_Search, RawUI_RefreshHome
'
' No line-continuation characters are used.
'==========================================================

Private Const SH_RHOME As String = "RAW_Home"
Private Const SH_REDIT As String = "RAW_Editor"
Private Const SH_RSEARCH As String = "RAW_Search"

Public Sub RawUI_Setup(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set ws = RGetSheet(SH_REDIT)
    ws.Cells.Clear
    RDeleteButtons ws

    ws.Range("A1").Value2 = "IAQ RAW File Editor"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 14
    ws.Range("A2").Value2 = "Metadata registry first. Full brand parse comes later."

    ws.Range("A4").Value2 = "RAW File ID"
    ws.Range("A4").Font.Bold = True
    RDefineName "r_raw_file_id", ws.Range("B4")
    RDefineName "r_status_info", ws.Range("D4")
    ws.Range("D4").Value2 = "Ready. Import files or Load by ID."

    ws.Range("A6").Value2 = "File name"
    RDefineName "r_file_name", ws.Range("B6")
    ws.Range("A7").Value2 = "Original path"
    RDefineName "r_original_path", ws.Range("B7")
    ws.Range("A8").Value2 = "Equipment short ID (xxx-xx)"
    RDefineName "r_equipment_short_id", ws.Range("B8")
    ws.Range("A9").Value2 = "Equipment No. (EM-EQ-...)"
    RDefineName "r_equipment_no", ws.Range("B9")
    ws.Range("A10").Value2 = "Logging date (yyyymmdd / mmdd)"
    RDefineName "r_logging_date", ws.Range("B10")
    ws.Range("A11").Value2 = "Parameter"
    RDefineName "r_parameter", ws.Range("B11")
    ws.Range("A12").Value2 = "Format family"
    RDefineName "r_format_family", ws.Range("B12")
    ws.Range("A13").Value2 = "Project ID (optional)"
    RDefineName "r_project_id", ws.Range("B13")
    ws.Range("A14").Value2 = "Import status"
    RDefineName "r_import_status", ws.Range("B14")
    With ws.Range("B14").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="REGISTERED,PARSED,FAILED,DELETED"
    End With
    ws.Range("B14").Value2 = "REGISTERED"
    ws.Range("A15").Value2 = "Parse notes"
    RDefineName "r_parse_notes", ws.Range("B15")
    ws.Range("A16").Value2 = "Notes"
    RDefineName "r_notes", ws.Range("B16")
    ws.Range("A17").Value2 = "File size"
    RDefineName "r_file_size", ws.Range("B17")
    ws.Range("A18").Value2 = "SHA256"
    RDefineName "r_file_sha256", ws.Range("B18")

    RMakeButton ws, ws.Range("A20"), "Load by ID", "RawUI_Load"
    RMakeButton ws, ws.Range("C20"), "Save changes", "RawUI_Save"
    RMakeButton ws, ws.Range("E20"), "Delete row", "RawUI_Delete"
    RMakeButton ws, ws.Range("A22"), "Clear form", "RawUI_Clear"
    RMakeButton ws, ws.Range("C22"), "Import file(s)...", "RawUI_ImportFiles"

    ws.Columns("A").ColumnWidth = 32
    ws.Columns("B").ColumnWidth = 70
    ws.Columns("D").ColumnWidth = 55

    Set ws = RGetSheet(SH_RHOME)
    ws.Cells.Clear
    RDeleteButtons ws

    ws.Range("A1").Value2 = "IAQ RAW Data Management"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "SQLite database: " & DatabasePath()
    ws.Range("A3").Value2 = "Select downloaded instrument files, register to IAQ DB, then modify / delete / search."

    RMakeButton ws, ws.Range("A5"), "Import file(s)...", "RawUI_ImportFiles"
    RMakeButton ws, ws.Range("C5"), "Open RAW editor", "RawUI_OpenEditor"
    RMakeButton ws, ws.Range("A7"), "Search RAW files", "RawUI_OpenSearch"
    RMakeButton ws, ws.Range("C7"), "Refresh IAQ Home stats", "UI_RefreshDashboard"

    ws.Range("A10").Value2 = "Registered files:"
    ws.Range("A11").Value2 = "Parsed:"
    ws.Range("A12").Value2 = "Failed:"
    ws.Range("A13").Value2 = "Last refresh:"
    ws.Range("A10:A13").Font.Bold = True
    RDefineName "rs_total", ws.Range("B10")
    RDefineName "rs_parsed", ws.Range("B11")
    RDefineName "rs_failed", ws.Range("B12")
    RDefineName "rs_refresh", ws.Range("B13")
    RMakeButton ws, ws.Range("C10"), "Refresh statistics", "RawUI_RefreshHome"

    ws.Columns("A").ColumnWidth = 24
    ws.Columns("B").ColumnWidth = 28
    ws.Columns("C").ColumnWidth = 28

    Set ws = RGetSheet(SH_RSEARCH)
    ws.Cells.Clear
    RDeleteButtons ws

    ws.Range("A1").Value2 = "IAQ RAW Search"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 14
    ws.Range("A3").Value2 = "Search text (file / short ID / equipment / notes)"
    ws.Range("A3").Font.Bold = True
    RDefineName "r_search_text", ws.Range("B3")
    ws.Range("A4").Value2 = "Parameter filter"
    RDefineName "r_search_parameter", ws.Range("B4")
    With ws.Range("B4").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ALL,PM10,CO2,TVOC,O3,HCHO,NO2,Rn,H2S"
    End With
    ws.Range("B4").Value2 = "ALL"
    ws.Range("A5").Value2 = "Logging date filter (yyyymmdd / blank)"
    RDefineName "r_search_date", ws.Range("B5")
    RDefineName "r_search_info", ws.Range("D3")
    ws.Range("D3").Value2 = "Search then copy RAW File ID into the editor to Load."

    RMakeButton ws, ws.Range("A7"), "Search", "RawUI_Search"
    RMakeButton ws, ws.Range("C7"), "Open editor", "RawUI_OpenEditor"
    RMakeButton ws, ws.Range("E7"), "RAW home", "RawUI_OpenHome"

    ws.Range("A9").Value2 = "Results (newest first)."
    ws.Range("A9").Font.Bold = True

    ws.Columns("A").ColumnWidth = 42
    ws.Columns("B").ColumnWidth = 28
    ws.Columns("C").ColumnWidth = 18
    ws.Columns("D").ColumnWidth = 50

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    On Error Resume Next
    RawUI_RefreshHome True
    On Error GoTo 0

    If Not quiet Then MsgBox "RAW UI setup complete." & vbCrLf & vbCrLf & "Sheets: RAW_Home, RAW_Editor, RAW_Search.", vbInformation, "RAW UI Setup"

End Sub

Public Sub RawUI_OpenHome()

    ThisWorkbook.Worksheets(SH_RHOME).Activate

End Sub

Public Sub RawUI_OpenEditor()

    ThisWorkbook.Worksheets(SH_REDIT).Activate
    ThisWorkbook.Worksheets(SH_REDIT).Range("B4").Select

End Sub

Public Sub RawUI_OpenSearch()

    ThisWorkbook.Worksheets(SH_RSEARCH).Activate
    ThisWorkbook.Worksheets(SH_RSEARCH).Range("B3").Select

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
    If Not quiet Then RawUI_OpenEditor

End Sub

Public Sub RawUI_New(Optional ByVal quiet As Boolean = False)

    RawUI_Clear True
    RSetStatus "r_status_info", "New RAW row mode. Prefer Import file(s) for path metadata."
    RawUI_OpenEditor

End Sub

Public Sub RawUI_ImportFiles(Optional ByVal quiet As Boolean = False)

    Dim dialog As FileDialog
    Dim i As Long
    Dim path As String
    Dim imported As Long
    Dim skipped As Long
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
            parseNotes = "Filename did not match [EM-EQ-]xxx-xx-<logging date>. Registered with blank identity fields."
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

    RawUI_RefreshHome True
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

    RSetStatus "r_status_info", "Loaded RAW File ID " & rawId & "."
    If Not quiet Then RawUI_OpenEditor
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
    If rawId <= 0 Then Fail "Enter a RAW File ID first. Use Import for new files."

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

    If MsgBox("Delete RAW registry row?" & vbCrLf & "ID: " & rawId & vbCrLf & vbCrLf & "This removes the DB row only. The file on disk is not deleted.", vbYesNo + vbExclamation, "Confirm RAW Delete") <> vbYes Then Exit Sub

    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    RunSQL "DELETE FROM raw_file WHERE raw_file_id = ?;", Array(rawId)
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB

    RawUI_Clear True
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

Public Sub RawUI_Search(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim text As String
    Dim parameter As String
    Dim dateFilter As String
    Dim sql As String
    Dim likeValue As String
    Dim rows As Collection
    Dim headers As Variant
    Dim values As Variant
    Dim bindValues As Collection
    Dim args() As Variant
    Dim i As Long
    Dim r As Long
    Dim c As Long
    Dim message As String

    On Error GoTo Failed

    Set ws = ThisWorkbook.Worksheets(SH_RSEARCH)
    text = Trim$(RFormText("r_search_text"))
    parameter = UCase$(Trim$(RFormText("r_search_parameter")))
    dateFilter = Trim$(RFormText("r_search_date"))
    If Len(parameter) = 0 Then parameter = "ALL"

    sql = "SELECT raw_file_id,file_name,equipment_short_id,equipment_no,logging_date,parameter,format_family,import_status,updated_at FROM raw_file WHERE import_status <> 'DELETED'"
    Set bindValues = New Collection

    If parameter <> "ALL" Then
        sql = sql & " AND UPPER(IFNULL(parameter,'')) = ?"
        bindValues.Add parameter
    End If

    If Len(dateFilter) > 0 Then
        sql = sql & " AND logging_date = ?"
        bindValues.Add dateFilter
    End If

    If Len(text) > 0 Then
        likeValue = "%" & text & "%"
        sql = sql & " AND (IFNULL(file_name,'') LIKE ? OR IFNULL(equipment_short_id,'') LIKE ? OR IFNULL(equipment_no,'') LIKE ? OR IFNULL(notes,'') LIKE ? OR IFNULL(parse_notes,'') LIKE ?)"
        For i = 1 To 5
            bindValues.Add likeValue
        Next i
    End If

    sql = sql & " ORDER BY updated_at DESC, raw_file_id DESC LIMIT 500;"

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

    ws.Range("A10:Z500").ClearContents
    If rows.Count < 1 Then Fail "Search returned no header row."

    headers = rows(1)
    For c = 0 To UBound(headers)
        ws.Cells(10, c + 1).Value2 = headers(c)
        ws.Cells(10, c + 1).Font.Bold = True
    Next c

    For r = 2 To rows.Count
        values = rows(r)
        For c = 0 To UBound(values)
            If Not IsNull(values(c)) Then ws.Cells(9 + r, c + 1).Value2 = values(c)
        Next c
    Next r

    RSetStatus "r_search_info", "Found " & (rows.Count - 1) & " RAW file(s)."
    If Not quiet Then MsgBox "Found " & (rows.Count - 1) & " RAW file(s).", vbInformation, "RAW Search"
    Exit Sub

Failed:
    CloseDB
    message = Err.Description
    RSetStatus "r_search_info", message
    If Not quiet Then MsgBox message, vbCritical, "RAW Search Failed"

End Sub

Public Sub RawUI_RefreshHome(Optional ByVal quiet As Boolean = False)

    Dim message As String

    On Error GoTo Failed

    OpenDB DatabasePath()
    RRange("rs_total").Value2 = RScalarLong("SELECT COUNT(*) FROM raw_file WHERE import_status <> 'DELETED';")
    RRange("rs_parsed").Value2 = RScalarLong("SELECT COUNT(*) FROM raw_file WHERE import_status='PARSED';")
    RRange("rs_failed").Value2 = RScalarLong("SELECT COUNT(*) FROM raw_file WHERE import_status='FAILED';")
    RRange("rs_refresh").Value2 = Format$(Now, "yyyy-mm-dd hh:nn:ss")
    CloseDB
    Exit Sub

Failed:
    CloseDB
    message = Err.Description
    If Not quiet Then MsgBox message, vbCritical, "RAW Home Refresh Failed"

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

Private Function RScalarLong(ByVal sql As String) As Long

    Dim rows As Collection

    Set rows = QueryRows(sql)
    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then RScalarLong = CLng(Val(CStr(rows(2)(0))))
    End If

End Function

Private Function NullIfBlank(ByVal text As String) As Variant

    If Len(Trim$(text)) = 0 Then
        NullIfBlank = Null
    Else
        NullIfBlank = text
    End If

End Function
