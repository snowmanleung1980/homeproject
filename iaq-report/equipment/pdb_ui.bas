Attribute VB_Name = "pdb_ui"
Option Explicit

'==========================================================
' Project List UI (aligned with equipment UI style)
' Windows x64 + Excel VBA7 64-bit ONLY
'
' Requires: edb.bas, pdb.bas, sqlite3.dll beside workbook
' Sheets: Project_Home, Project_Editor, Project_Search
'
' Public macros:
'   ProjectUI_Setup, ProjectUI_OpenHome, ProjectUI_OpenEditor
'   ProjectUI_OpenSearch, ProjectUI_New, ProjectUI_Clear
'   ProjectUI_Load, ProjectUI_Save, ProjectUI_Delete
'   ProjectUI_Search, ProjectUI_RefreshHome
'
' No line-continuation characters are used.
'==========================================================

Private Const SH_PHOME As String = "Project_Home"
Private Const SH_PEDIT As String = "Project_Editor"
Private Const SH_PSEARCH As String = "Project_Search"
Private Const PFORM_FIRST As Long = 6

Public Sub ProjectUI_Setup(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim fields As Collection
    Dim field As Variant
    Dim i As Long
    Dim r As Long
    Dim half As Long
    Dim btnRow As Long
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set fields = ProjectFieldMappings()
    half = (fields.Count + 1) \ 2

    Set ws = PGetSheet(SH_PEDIT)
    ws.Cells.Clear
    PDeleteButtons ws

    ws.Range("A1").Value2 = "IAQ Project Editor"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 14

    ws.Range("A3").Value2 = "Project Key"
    ws.Range("A3").Font.Bold = True
    PDefineName "p_project_key", ws.Range("B3")
    ws.Range("D3").Value2 = "Record Status"
    PDefineName "p_record_status", ws.Range("E3")
    With ws.Range("E3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ACTIVE,ARCHIVED"
    End With
    ws.Range("E3").Value2 = "ACTIVE"
    PDefineName "p_status_info", ws.Range("G3")
    ws.Range("G3").Value2 = "Ready. Enter Project Key then Load / Save."

    ws.Range("A5").Value2 = "Project fields. Save writes IAQ.db only. Project List.xlsm year sheets stay as the source workbook."
    ws.Range("A5").Font.Bold = True

    For i = 1 To fields.Count
        field = fields(i)
        If i <= half Then
            r = PFORM_FIRST + i - 1
            ws.Cells(r, 1).Value2 = Split(CStr(field(1)), "|")(0)
            PDefineName "p_" & CStr(field(0)), ws.Cells(r, 2)
        Else
            r = PFORM_FIRST + i - half - 1
            ws.Cells(r, 4).Value2 = Split(CStr(field(1)), "|")(0)
            PDefineName "p_" & CStr(field(0)), ws.Cells(r, 5)
        End If
    Next i

    On Error Resume Next
    With PRange("p_status").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="PLANNED,IN_PROGRESS,COMPLETED,CANCELLED"
    End With
    With PRange("p_source_team").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="TLA,EHS,OTHER"
    End With
    On Error GoTo 0

    btnRow = PFORM_FIRST + half + 2
    PMakeButton ws, ws.Cells(3, 7).Offset(1, 0), "Load project", "ProjectUI_Load"
    PMakeButton ws, ws.Cells(btnRow, 1), "Save to IAQ DB", "ProjectUI_Save"
    PMakeButton ws, ws.Cells(btnRow, 3), "New project mode", "ProjectUI_New"
    PMakeButton ws, ws.Cells(btnRow, 5), "Delete project", "ProjectUI_Delete"
    PMakeButton ws, ws.Cells(btnRow, 7), "Clear form", "ProjectUI_Clear"

    ws.Columns("A").ColumnWidth = 34
    ws.Columns("B").ColumnWidth = 36
    ws.Columns("C").ColumnWidth = 14
    ws.Columns("D").ColumnWidth = 34
    ws.Columns("E").ColumnWidth = 36
    ws.Columns("G").ColumnWidth = 58

    Set ws = PGetSheet(SH_PHOME)
    ws.Cells.Clear
    PDeleteButtons ws

    ws.Range("A1").Value2 = "IAQ Project"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "SQLite database: " & DatabasePath()
    ws.Range("A3").Value2 = "Part of IAQ system.xlsm. Colleague manual list: Project List.xlsm (seed/overlay into DB)."

    PMakeButton ws, ws.Range("A5"), "Open project editor", "ProjectUI_OpenEditor"
    PMakeButton ws, ws.Range("C5"), "Add new project", "ProjectUI_New"
    PMakeButton ws, ws.Range("A7"), "Search projects", "ProjectUI_OpenSearch"
    PMakeButton ws, ws.Range("C7"), "Seed/overlay from Project List.xlsm", "Project_SyncFromManualWorkbook"

    ws.Range("A10").Value2 = "Total projects:"
    ws.Range("A11").Value2 = "Active:"
    ws.Range("A12").Value2 = "Archived:"
    ws.Range("A13").Value2 = "Completed:"
    ws.Range("A14").Value2 = "Last refresh:"
    ws.Range("A10:A14").Font.Bold = True
    PDefineName "ps_total", ws.Range("B10")
    PDefineName "ps_active", ws.Range("B11")
    PDefineName "ps_archived", ws.Range("B12")
    PDefineName "ps_completed", ws.Range("B13")
    PDefineName "ps_refresh", ws.Range("B14")
    PMakeButton ws, ws.Range("C10"), "Refresh statistics", "ProjectUI_RefreshHome"

    ws.Columns("A").ColumnWidth = 24
    ws.Columns("B").ColumnWidth = 28
    ws.Columns("C").ColumnWidth = 28

    Set ws = PGetSheet(SH_PSEARCH)
    ws.Cells.Clear
    PDeleteButtons ws

    ws.Range("A1").Value2 = "IAQ Project Search"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 14
    ws.Range("A3").Value2 = "Search text (project key / company / contact / site / quotation)"
    ws.Range("A3").Font.Bold = True
    PDefineName "p_search_text", ws.Range("B3")
    ws.Range("A4").Value2 = "Status filter"
    PDefineName "p_search_status", ws.Range("B4")
    With ws.Range("B4").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ALL,PLANNED,IN_PROGRESS,COMPLETED,CANCELLED"
    End With
    ws.Range("B4").Value2 = "ALL"
    ws.Range("A5").Value2 = "Year filter (blank = all)"
    PDefineName "p_search_year", ws.Range("B5")
    ws.Range("A6").Value2 = "Team filter"
    PDefineName "p_search_team", ws.Range("B6")
    With ws.Range("B6").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ALL,TLA,EHS,OTHER"
    End With
    ws.Range("B6").Value2 = "ALL"
    PDefineName "p_search_info", ws.Range("D3")
    ws.Range("D3").Value2 = "Enter criteria then Search. Copy Project Key into editor to Load."

    PMakeButton ws, ws.Range("A8"), "Search", "ProjectUI_Search"
    PMakeButton ws, ws.Range("C8"), "Open editor", "ProjectUI_OpenEditor"
    PMakeButton ws, ws.Range("E8"), "Project home", "ProjectUI_OpenHome"

    ws.Range("A10").Value2 = "Results (newest updated first)."
    ws.Range("A10").Font.Bold = True

    ws.Columns("A").ColumnWidth = 42
    ws.Columns("B").ColumnWidth = 28
    ws.Columns("C").ColumnWidth = 18
    ws.Columns("D").ColumnWidth = 50

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    On Error Resume Next
    ProjectUI_RefreshHome True
    On Error GoTo 0

    If Not quiet Then MsgBox "Project UI setup complete." & vbCrLf & vbCrLf & "Sheets: Project_Home, Project_Editor, Project_Search.", vbInformation, "Project UI Setup"

End Sub

Public Sub ProjectUI_OpenHome()

    ThisWorkbook.Worksheets(SH_PHOME).Activate

End Sub

Public Sub ProjectUI_OpenEditor()

    ThisWorkbook.Worksheets(SH_PEDIT).Activate
    ThisWorkbook.Worksheets(SH_PEDIT).Range("B3").Select

End Sub

Public Sub ProjectUI_OpenSearch()

    ThisWorkbook.Worksheets(SH_PSEARCH).Activate
    ThisWorkbook.Worksheets(SH_PSEARCH).Range("B3").Select

End Sub

Public Sub ProjectUI_Clear(Optional ByVal quiet As Boolean = False)

    Dim fields As Collection
    Dim field As Variant

    Set fields = ProjectFieldMappings()
    For Each field In fields
        On Error Resume Next
        PRange("p_" & CStr(field(0))).ClearContents
        On Error GoTo 0
    Next field

    On Error Resume Next
    PRange("p_project_key").ClearContents
    PRange("p_record_status").Value2 = "ACTIVE"
    On Error GoTo 0

    PSetStatus "p_status_info", "Form cleared."
    If Not quiet Then ProjectUI_OpenEditor

End Sub

Public Sub ProjectUI_New(Optional ByVal quiet As Boolean = False)

    ProjectUI_Clear True
    PSetStatus "p_status_info", "New project mode. Fill fields then Save."
    ProjectUI_OpenEditor

End Sub

Public Sub ProjectUI_Load(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim rows As Collection
    Dim headers As Variant
    Dim values As Variant
    Dim fields As Collection
    Dim field As Variant
    Dim message As String

    On Error GoTo Failed

    key = NormalizeProjectKey(PFormText("p_project_key"))

    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT * FROM project WHERE project_key = ?;", Array(key))
    CloseDB

    If rows.Count < 2 Then Fail "Project not found: " & key

    headers = rows(1)
    values = rows(2)
    Set fields = ProjectFieldMappings()

    For Each field In fields
        On Error Resume Next
        PRange("p_" & CStr(field(0))).Value2 = PLookup(headers, values, CStr(field(0)))
        On Error GoTo 0
    Next field

    On Error Resume Next
    PRange("p_record_status").Value2 = PLookup(headers, values, "record_status")
    On Error GoTo 0

    PSetStatus "p_status_info", "Loaded " & key & "."
    If Not quiet Then ProjectUI_OpenEditor
    Exit Sub

Failed:
    CloseDB
    message = Err.Description
    PSetStatus "p_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "Load Project Failed"

End Sub

Public Sub ProjectUI_Save(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim fields As Collection
    Dim field As Variant
    Dim names As String
    Dim placeholders As String
    Dim updates As String
    Dim values() As Variant
    Dim count As Long
    Dim sql As String
    Dim recordStatus As String
    Dim statusValue As String
    Dim inTransaction As Boolean
    Dim message As String
    Dim suggested As String

    On Error GoTo Failed

    key = Trim$(PFormText("p_project_key"))
    If Len(key) = 0 Then
        suggested = SuggestProjectKey(PFormText("p_tla_report_no"), PFormText("p_quotation_no"), PFormText("p_sgs_report_no"))
        key = suggested
        PRange("p_project_key").Value2 = key
    End If
    key = NormalizeProjectKey(key)

    recordStatus = UCase$(Trim$(PFormText("p_record_status")))
    If Len(recordStatus) = 0 Then recordStatus = "ACTIVE"
    If recordStatus <> "ACTIVE" And recordStatus <> "ARCHIVED" Then Fail "Record Status must be ACTIVE or ARCHIVED."

    statusValue = UCase$(Trim$(PFormText("p_status")))
    If Len(statusValue) = 0 Then statusValue = "PLANNED"

    Set fields = ProjectFieldMappings()
    ReDim values(0 To fields.Count + 2)

    values(0) = key
    names = "project_key"
    placeholders = "?"
    updates = "project_key=excluded.project_key"
    count = 1

    For Each field In fields
        values(count) = PConvertForm("p_" & CStr(field(0)), CStr(field(2)))
        If CStr(field(0)) = "status" And (IsNull(values(count)) Or Len(CStr(values(count))) = 0) Then values(count) = statusValue
        names = names & "," & CStr(field(0))
        placeholders = placeholders & ",?"
        updates = updates & "," & CStr(field(0)) & "=excluded." & CStr(field(0))
        count = count + 1
    Next field

    values(count) = recordStatus
    names = names & ",record_status,updated_at"
    placeholders = placeholders & ",?,datetime('now')"
    updates = updates & ",record_status=excluded.record_status,updated_at=datetime('now')"

    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    sql = "INSERT INTO project(" & names & ") VALUES (" & placeholders & ") ON CONFLICT(project_key) DO UPDATE SET " & updates & ";"
    RunSQL sql, values

    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB

    PSetStatus "p_status_info", "Saved " & key & " to IAQ.db."
    If Not quiet Then MsgBox "Project saved." & vbCrLf & key, vbInformation, "Project Save"
    Exit Sub

Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    PSetStatus "p_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "Project Save Failed"

End Sub

Public Sub ProjectUI_Delete(Optional ByVal quiet As Boolean = False)

    Dim key As String
    Dim message As String
    Dim inTransaction As Boolean

    On Error GoTo Failed

    key = NormalizeProjectKey(PFormText("p_project_key"))

    If MsgBox("Delete project from IAQ.db?" & vbCrLf & vbCrLf & key & vbCrLf & vbCrLf & "Hard delete. Blocked if RAW files still reference this project.", vbYesNo + vbExclamation, "Confirm Delete") <> vbYes Then Exit Sub

    OpenDB DatabasePath()

    If Not ProjectExists(key) Then
        CloseDB
        Fail "Project not found: " & key
    End If

    If ProjectHasRawFiles(key) Then
        CloseDB
        Fail "Cannot delete " & key & " while RAW files still reference it. Delete or unlink those RAW rows first."
    End If

    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    RunSQL "DELETE FROM project WHERE project_key = ?;", Array(key)
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB

    ProjectUI_Clear True
    PSetStatus "p_status_info", "Deleted " & key & "."
    If Not quiet Then MsgBox "Deleted " & key, vbInformation, "Project Delete"
    Exit Sub

Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0
    PSetStatus "p_status_info", message
    If Not quiet Then MsgBox message, vbCritical, "Project Delete Failed"

End Sub

Public Sub ProjectUI_Search(Optional ByVal quiet As Boolean = False)

    Dim ws As Worksheet
    Dim text As String
    Dim statusFilter As String
    Dim yearFilter As String
    Dim teamFilter As String
    Dim sql As String
    Dim likeValue As String
    Dim rows As Collection
    Dim headers As Variant
    Dim values As Variant
    Dim r As Long
    Dim c As Long
    Dim message As String
    Dim bindValues As Collection
    Dim args() As Variant
    Dim i As Long

    On Error GoTo Failed

    Set ws = ThisWorkbook.Worksheets(SH_PSEARCH)
    text = Trim$(PFormText("p_search_text"))
    statusFilter = UCase$(Trim$(PFormText("p_search_status")))
    yearFilter = Trim$(PFormText("p_search_year"))
    teamFilter = UCase$(Trim$(PFormText("p_search_team")))

    If Len(statusFilter) = 0 Then statusFilter = "ALL"
    If Len(teamFilter) = 0 Then teamFilter = "ALL"

    sql = "SELECT project_key,quotation_no,tla_report_no,company,contact_person,site_premises,status,year,source_team,updated_at FROM project WHERE record_status='ACTIVE'"
    Set bindValues = New Collection

    If statusFilter <> "ALL" Then
        sql = sql & " AND UPPER(IFNULL(status,'')) = ?"
        bindValues.Add statusFilter
    End If

    If Len(yearFilter) > 0 Then
        sql = sql & " AND year = ?"
        bindValues.Add CLng(Val(yearFilter))
    End If

    If teamFilter <> "ALL" Then
        sql = sql & " AND UPPER(IFNULL(source_team,'')) = ?"
        bindValues.Add teamFilter
    End If

    If Len(text) > 0 Then
        likeValue = "%" & text & "%"
        sql = sql & " AND (project_key LIKE ? OR IFNULL(quotation_no,'') LIKE ? OR IFNULL(tla_report_no,'') LIKE ? OR IFNULL(company,'') LIKE ? OR IFNULL(contact_person,'') LIKE ? OR IFNULL(site_premises,'') LIKE ? OR IFNULL(sgs_report_no,'') LIKE ?)"
        For i = 1 To 7
            bindValues.Add likeValue
        Next i
    End If

    sql = sql & " ORDER BY updated_at DESC, project_key LIMIT 500;"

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

    ws.Range("A11:Z500").ClearContents

    If rows.Count < 1 Then Fail "Search returned no header row."

    headers = rows(1)
    For c = 0 To UBound(headers)
        ws.Cells(11, c + 1).Value2 = headers(c)
        ws.Cells(11, c + 1).Font.Bold = True
    Next c

    For r = 2 To rows.Count
        values = rows(r)
        For c = 0 To UBound(values)
            If Not IsNull(values(c)) Then ws.Cells(10 + r, c + 1).Value2 = values(c)
        Next c
    Next r

    PSetStatus "p_search_info", "Found " & (rows.Count - 1) & " project(s)."
    If Not quiet Then MsgBox "Found " & (rows.Count - 1) & " project(s).", vbInformation, "Project Search"
    Exit Sub

Failed:
    CloseDB
    message = Err.Description
    PSetStatus "p_search_info", message
    If Not quiet Then MsgBox message, vbCritical, "Project Search Failed"

End Sub

Public Sub ProjectUI_RefreshHome(Optional ByVal quiet As Boolean = False)

    Dim message As String

    On Error GoTo Failed

    OpenDB DatabasePath()
    PRange("ps_total").Value2 = PScalarLong("SELECT COUNT(*) FROM project;")
    PRange("ps_active").Value2 = PScalarLong("SELECT COUNT(*) FROM project WHERE record_status='ACTIVE';")
    PRange("ps_archived").Value2 = PScalarLong("SELECT COUNT(*) FROM project WHERE record_status='ARCHIVED';")
    PRange("ps_completed").Value2 = PScalarLong("SELECT COUNT(*) FROM project WHERE UPPER(IFNULL(status,''))='COMPLETED';")
    PRange("ps_refresh").Value2 = Format$(Now, "yyyy-mm-dd hh:nn:ss")
    CloseDB
    Exit Sub

Failed:
    CloseDB
    message = Err.Description
    If Not quiet Then MsgBox message, vbCritical, "Project Home Refresh Failed"

End Sub

Private Function PGetSheet(ByVal sheetName As String) As Worksheet

    On Error Resume Next
    Set PGetSheet = ThisWorkbook.Worksheets(sheetName)
    On Error GoTo 0

    If PGetSheet Is Nothing Then
        Set PGetSheet = ThisWorkbook.Worksheets.Add(After:=ThisWorkbook.Worksheets(ThisWorkbook.Worksheets.Count))
        PGetSheet.Name = sheetName
    End If

End Function

Private Sub PDefineName(ByVal nm As String, ByVal target As Range)

    On Error Resume Next
    ThisWorkbook.Names(nm).Delete
    On Error GoTo 0
    ThisWorkbook.Names.Add Name:=nm, RefersTo:="=" & target.Address(External:=True)

End Sub

Private Sub PMakeButton(ByVal ws As Worksheet, ByVal anchor As Range, ByVal caption As String, ByVal macroName As String)

    Dim btn As Button

    Set btn = ws.Buttons.Add(anchor.Left, anchor.Top, 150, 26)
    btn.Caption = caption
    btn.OnAction = macroName
    btn.Font.Size = 10

End Sub

Private Sub PDeleteButtons(ByVal ws As Worksheet)

    Dim btn As Button

    For Each btn In ws.Buttons
        btn.Delete
    Next btn

End Sub

Private Function PRange(ByVal nm As String) As Range

    Set PRange = ThisWorkbook.Names(nm).RefersToRange

End Function

Private Function PFormText(ByVal nm As String) As String

    Dim value As Variant

    On Error Resume Next
    value = PRange(nm).Value2
    On Error GoTo 0

    If IsError(value) Or IsEmpty(value) Or IsNull(value) Then Exit Function
    PFormText = Trim$(CStr(value))

End Function

Private Sub PSetStatus(ByVal nm As String, ByVal message As String)

    On Error Resume Next
    PRange(nm).Value2 = message
    On Error GoTo 0

End Sub

Private Function PLookup(ByVal headers As Variant, ByVal values As Variant, ByVal columnName As String) As Variant

    Dim i As Long

    For i = 0 To UBound(headers)
        If StrComp(CStr(headers(i)), columnName, vbTextCompare) = 0 Then
            PLookup = values(i)
            Exit Function
        End If
    Next i

End Function

Private Function PConvertForm(ByVal nm As String, ByVal kind As String) As Variant

    Dim text As String

    text = PFormText(nm)
    If Len(text) = 0 Then
        PConvertForm = Null
        Exit Function
    End If

    Select Case UCase$(kind)
        Case "INTEGER"
            If IsNumeric(text) Then
                PConvertForm = CLng(Val(text))
            Else
                PConvertForm = Null
            End If
        Case "REAL"
            If IsNumeric(text) Then
                PConvertForm = CDbl(Val(text))
            Else
                PConvertForm = Null
            End If
        Case Else
            PConvertForm = text
    End Select

End Function

Private Function PScalarLong(ByVal sql As String) As Long

    Dim rows As Collection

    Set rows = QueryRows(sql)
    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then PScalarLong = CLng(Val(CStr(rows(2)(0))))
    End If

End Function
