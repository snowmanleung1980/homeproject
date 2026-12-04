Attribute VB_Name = "pdb_ui"
Option Explicit

'==========================================================
' IAQ system Projects sheet (master-detail)
' Windows x64 + Excel VBA7 64-bit ONLY
' No line-continuation characters are used.
'==========================================================

Private Const SH_PROJ As String = "Projects"
Private Const LIST_HEADER As Long = 5
Private Const LIST_FIRST As Long = 6
Private Const DETAIL_COL As Long = 8
Private Const PFORM_FIRST As Long = 8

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

    Set ws = PGetSheet(SH_PROJ)
    ws.Cells.Clear
    PDeleteButtons ws
    ws.Cells.Font.Name = "Segoe UI"
    ws.Cells.Font.Size = 10
    ws.Tab.Color = RGB(71, 85, 105)

    ws.Range("A1").Value2 = "Projects"
    ws.Range("A1").Font.Bold = True
    ws.Range("A1").Font.Size = 16
    ws.Range("A2").Value2 = "Master list + detail. Save writes IAQ.db only. Manual source: Project List.xlsm"

    ws.Range("A3").Value2 = "Search"
    PDefineName "p_search_text", ws.Range("B3")
    ws.Range("C3").Value2 = "Status"
    PDefineName "p_search_status", ws.Range("D3")
    With ws.Range("D3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ALL,PLANNED,IN_PROGRESS,COMPLETED,CANCELLED"
    End With
    ws.Range("D3").Value2 = "ALL"
    ws.Range("E3").Value2 = "Year"
    PDefineName "p_search_year", ws.Range("F3")
    ws.Range("G3").Value2 = "Team"
    PDefineName "p_search_team", ws.Range("H3")
    With ws.Range("H3").Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ALL,TLA,EHS,OTHER"
    End With
    ws.Range("H3").Value2 = "ALL"
    PDefineName "p_search_info", ws.Range("J3")
    ws.Range("J3").Value2 = "Ready."

    PMakeButton ws, ws.Range("A4"), "Apply Filter", "ProjectUI_ApplyFilter"
    PMakeButton ws, ws.Range("C4"), "Reset", "ProjectUI_ResetFilter"
    PMakeButton ws, ws.Range("E4"), "+ New Project", "ProjectUI_New"
    PMakeButton ws, ws.Range("G4"), "Save Changes", "ProjectUI_Save"
    PMakeButton ws, ws.Range("I4"), "Load Selected", "ProjectUI_LoadSelected"
    PMakeButton ws, ws.Range("K4"), "Export List", "ProjectUI_ExportList"
    PMakeButton ws, ws.Range("M4"), "Home", "UI_OpenHome"
    PMakeButton ws, ws.Range("O4"), "Seed Project List", "Project_SyncFromManualWorkbook"

    ws.Cells(LIST_HEADER, 2).Value2 = "Project No."
    ws.Cells(LIST_HEADER, 3).Value2 = "Project Name / Site"
    ws.Cells(LIST_HEADER, 4).Value2 = "Client"
    ws.Cells(LIST_HEADER, 5).Value2 = "Site / District"
    ws.Cells(LIST_HEADER, 6).Value2 = "Status"
    ws.Range(ws.Cells(LIST_HEADER, 2), ws.Cells(LIST_HEADER, 6)).Font.Bold = True

    ws.Cells(5, DETAIL_COL).Value2 = "Detail"
    ws.Cells(5, DETAIL_COL).Font.Bold = True
    ws.Cells(5, DETAIL_COL).Font.Size = 12
    PDefineName "p_status_info", ws.Cells(5, DETAIL_COL + 2)
    ws.Cells(5, DETAIL_COL + 2).Value2 = "Select a row or enter Project Key then Load."

    ws.Cells(6, DETAIL_COL).Value2 = "Project Key"
    ws.Cells(6, DETAIL_COL).Font.Bold = True
    PDefineName "p_project_key", ws.Cells(6, DETAIL_COL + 1)
    With ws.Cells(6, DETAIL_COL + 1).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="=_SYS_STATE!$E$9:$E$500"
    End With
    ws.Cells(6, DETAIL_COL + 2).Value2 = "Record Status"
    PDefineName "p_record_status", ws.Cells(6, DETAIL_COL + 3)
    With ws.Cells(6, DETAIL_COL + 3).Validation
        .Delete
        .Add Type:=xlValidateList, AlertStyle:=xlValidAlertStop, Formula1:="ACTIVE,ARCHIVED"
    End With
    ws.Cells(6, DETAIL_COL + 3).Value2 = "ACTIVE"
    ws.Cells(7, DETAIL_COL).Value2 = "Source"
    PDefineName "p_seed_badge", ws.Cells(7, DETAIL_COL + 1)

    For i = 1 To fields.Count
        field = fields(i)
        If i <= half Then
            r = PFORM_FIRST + i - 1
            ws.Cells(r, DETAIL_COL).Value2 = Split(CStr(field(1)), "|")(0)
            PDefineName "p_" & CStr(field(0)), ws.Cells(r, DETAIL_COL + 1)
        Else
            r = PFORM_FIRST + i - half - 1
            ws.Cells(r, DETAIL_COL + 2).Value2 = Split(CStr(field(1)), "|")(0)
            PDefineName "p_" & CStr(field(0)), ws.Cells(r, DETAIL_COL + 3)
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
    PMakeButton ws, ws.Cells(btnRow, DETAIL_COL), "Load project", "ProjectUI_Load"
    PMakeButton ws, ws.Cells(btnRow, DETAIL_COL + 2), "Delete project", "ProjectUI_Delete"
    PMakeButton ws, ws.Cells(btnRow, DETAIL_COL + 4), "Clear form", "ProjectUI_Clear"

    ws.Cells(btnRow + 2, DETAIL_COL).Value2 = "Linked RAW files"
    ws.Cells(btnRow + 2, DETAIL_COL).Font.Bold = True
    PDefineName "p_raw_anchor", ws.Cells(btnRow + 3, DETAIL_COL)
    PMakeButton ws, ws.Cells(btnRow + 2, DETAIL_COL + 2), "Jump to RAW", "ProjectUI_JumpRAW"

    ws.Columns("B").ColumnWidth = 16
    ws.Columns("C").ColumnWidth = 28
    ws.Columns("D").ColumnWidth = 22
    ws.Columns("E").ColumnWidth = 22
    ws.Columns("F").ColumnWidth = 12
    ws.Columns("H").ColumnWidth = 28
    ws.Columns("I").ColumnWidth = 28
    ws.Columns("J").ColumnWidth = 22
    ws.Columns("K").ColumnWidth = 28

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen

    On Error Resume Next
    ProjectUI_ApplyFilter True
    On Error GoTo 0

    If Not quiet Then MsgBox "Projects sheet ready.", vbInformation, "Project UI Setup"

End Sub

Public Sub ProjectUI_OpenProjects()
    ThisWorkbook.Worksheets(SH_PROJ).Activate
End Sub

Public Sub ProjectUI_OpenHome()
    ProjectUI_OpenProjects
End Sub

Public Sub ProjectUI_OpenEditor()
    ProjectUI_OpenProjects
    On Error Resume Next
    PRange("p_project_key").Select
    On Error GoTo 0
End Sub

Public Sub ProjectUI_OpenSearch()
    ProjectUI_OpenProjects
End Sub

Public Sub ProjectUI_ResetFilter(Optional ByVal quiet As Boolean = False)
    On Error Resume Next
    PRange("p_search_text").ClearContents
    PRange("p_search_status").Value2 = "ALL"
    PRange("p_search_year").ClearContents
    PRange("p_search_team").Value2 = "ALL"
    On Error GoTo 0
    ProjectUI_ApplyFilter quiet
End Sub

Public Sub ProjectUI_ApplyFilter(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim text As String
    Dim statusFilter As String
    Dim yearFilter As String
    Dim teamFilter As String
    Dim sql As String
    Dim likeValue As String
    Dim rows As Collection
    Dim values As Variant
    Dim r As Long
    Dim c As Long
    Dim message As String
    Dim bindValues As Collection
    Dim args() As Variant
    Dim i As Long

    On Error GoTo Failed
    Set ws = ThisWorkbook.Worksheets(SH_PROJ)
    text = Trim$(PFormText("p_search_text"))
    statusFilter = UCase$(Trim$(PFormText("p_search_status")))
    yearFilter = Trim$(PFormText("p_search_year"))
    teamFilter = UCase$(Trim$(PFormText("p_search_team")))
    If Len(statusFilter) = 0 Then statusFilter = "ALL"
    If Len(teamFilter) = 0 Then teamFilter = "ALL"

    sql = "SELECT project_key,IFNULL(site_premises,project_key),company,site_premises,status FROM project WHERE record_status='ACTIVE'"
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

    ws.Range(ws.Cells(LIST_FIRST, 2), ws.Cells(500, 6)).ClearContents
    For r = 2 To rows.Count
        values = rows(r)
        For c = 0 To UBound(values)
            If Not IsNull(values(c)) Then ws.Cells(LIST_FIRST + r - 2, c + 2).Value2 = values(c)
        Next c
    Next r
    PSetStatus "p_search_info", "Listed " & (rows.Count - 1) & " project(s)."
    If Not quiet Then MsgBox "Listed " & (rows.Count - 1) & " project(s).", vbInformation, "Projects"
    Exit Sub
Failed:
    CloseDB
    message = Err.Description
    PSetStatus "p_search_info", message
    If Not quiet Then MsgBox message, vbCritical, "Project Filter Failed"
End Sub

Public Sub ProjectUI_Search(Optional ByVal quiet As Boolean = False)
    ProjectUI_ApplyFilter quiet
End Sub

Public Sub ProjectUI_LoadSelected(Optional ByVal quiet As Boolean = False)
    Dim ws As Worksheet
    Dim key As String
    Dim r As Long
    Set ws = ThisWorkbook.Worksheets(SH_PROJ)
    r = ActiveCell.Row
    If r < LIST_FIRST Then Exit Sub
    key = Trim$(CStr(ws.Cells(r, 2).Value2))
    If Len(key) = 0 Then Exit Sub
    PRange("p_project_key").Value2 = key
    ProjectUI_Load quiet
End Sub

Public Sub ProjectUI_SheetSelectionChange(ByVal Sh As Object, ByVal Target As Range)
    Dim key As String
    If Sh Is Nothing Then Exit Sub
    If StrComp(Sh.Name, SH_PROJ, vbTextCompare) <> 0 Then Exit Sub
    If Target.Rows.Count > 1 Or Target.Columns.Count > 1 Then Exit Sub
    If Target.Row < LIST_FIRST Then Exit Sub
    If Target.Column < 2 Or Target.Column > 6 Then Exit Sub
    key = Trim$(CStr(Sh.Cells(Target.Row, 2).Value2))
    If Len(key) = 0 Then Exit Sub
    If StrComp(key, PFormText("p_project_key"), vbTextCompare) = 0 Then Exit Sub
    On Error Resume Next
    PRange("p_project_key").Value2 = key
    ProjectUI_Load True
    On Error GoTo 0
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
    PRange("p_seed_badge").ClearContents
    On Error GoTo 0
    PSetStatus "p_status_info", "Form cleared."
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
    Dim sourceSheet As String
    Dim anchor As Range
    Dim ws As Worksheet
    Dim i As Long
    Dim j As Long

    On Error GoTo Failed
    key = NormalizeProjectKey(PFormText("p_project_key"))
    OpenDB DatabasePath()
    Set rows = QueryRows("SELECT * FROM project WHERE project_key = ?;", Array(key))
    If rows.Count < 2 Then
        CloseDB
        Fail "Project not found: " & key
    End If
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
    sourceSheet = CStr(PLookup(headers, values, "source_sheet") & "")
    If Len(sourceSheet) > 0 And sourceSheet <> "None" Then
        PRange("p_seed_badge").Value2 = "Seed-Managed (" & sourceSheet & ")"
    Else
        PRange("p_seed_badge").Value2 = "UI / local"
    End If
    On Error GoTo 0

    Set rows = QueryRows("SELECT raw_file_id,file_name,equipment_short_id,logging_date,parameter,import_status FROM raw_file WHERE project_id=(SELECT project_id FROM project WHERE project_key=?) AND import_status <> 'DELETED' ORDER BY logging_date DESC LIMIT 50;", Array(key))
    CloseDB

    Set ws = ThisWorkbook.Worksheets(SH_PROJ)
    Set anchor = PRange("p_raw_anchor")
    ws.Range(anchor, anchor.Offset(60, 6)).ClearContents
    If rows.Count >= 1 Then
        headers = rows(1)
        For j = 0 To UBound(headers)
            anchor.Offset(0, j).Value2 = headers(j)
            anchor.Offset(0, j).Font.Bold = True
        Next j
        For i = 2 To rows.Count
            values = rows(i)
            For j = 0 To UBound(values)
                If Not IsNull(values(j)) Then anchor.Offset(i - 1, j).Value2 = values(j)
            Next j
        Next i
    End If

    PSetStatus "p_status_info", "Loaded " & key & "."
    If Not quiet Then MsgBox "Loaded " & key, vbInformation, "Load Project"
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
    UI_RefreshDropdownCaches True
    ProjectUI_ApplyFilter True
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
    If MsgBox("Delete project from IAQ.db?" & vbCrLf & key, vbYesNo + vbExclamation, "Confirm Delete") <> vbYes Then Exit Sub
    OpenDB DatabasePath()
    If Not ProjectExists(key) Then
        CloseDB
        Fail "Project not found: " & key
    End If
    If ProjectHasRawFiles(key) Then
        CloseDB
        Fail "Cannot delete " & key & " while RAW files still reference it."
    End If
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True
    RunSQL "DELETE FROM project WHERE project_key = ?;", Array(key)
    RunSQL "COMMIT;"
    inTransaction = False
    CloseDB
    ProjectUI_Clear True
    ProjectUI_ApplyFilter True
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

Public Sub ProjectUI_ExportList(Optional ByVal quiet As Boolean = False)
    Dim path As String
    Dim ws As Worksheet
    Dim exportWb As Workbook
    Dim lastRow As Long
    On Error GoTo Failed
    Set ws = ThisWorkbook.Worksheets(SH_PROJ)
    lastRow = ws.Cells(ws.Rows.Count, 2).End(xlUp).Row
    If lastRow < LIST_HEADER Then Fail "Nothing to export."
    path = ThisWorkbook.Path & Application.PathSeparator & "Project_Export_" & Format$(Now, "yyyymmdd_hhnnss") & ".xlsx"
    Set exportWb = Application.Workbooks.Add
    ws.Range(ws.Cells(LIST_HEADER, 2), ws.Cells(lastRow, 6)).Copy
    exportWb.Worksheets(1).Range("A1").PasteSpecial xlPasteValues
    Application.CutCopyMode = False
    exportWb.Worksheets(1).Name = "Projects"
    exportWb.SaveAs path, FileFormat:=51
    exportWb.Close False
    If Not quiet Then MsgBox "Exported:" & vbCrLf & path, vbInformation, "Export"
    Exit Sub
Failed:
    On Error Resume Next
    If Not exportWb Is Nothing Then exportWb.Close False
    On Error GoTo 0
    If Not quiet Then MsgBox Err.Description, vbCritical, "Export Failed"
End Sub

Public Sub ProjectUI_JumpRAW(Optional ByVal quiet As Boolean = False)
    Dim key As String
    key = Trim$(PFormText("p_project_key"))
    RawUI_OpenRAW
    On Error Resume Next
    ThisWorkbook.Names("r_filter_project").RefersToRange.Value2 = key
    RawUI_ApplyFilter True
    On Error GoTo 0
End Sub

Public Sub ProjectUI_RefreshHome(Optional ByVal quiet As Boolean = False)
    ProjectUI_ApplyFilter quiet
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
    Set btn = ws.Buttons.Add(anchor.Left, anchor.Top, 140, 26)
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
            If IsNumeric(text) Then PConvertForm = CLng(Val(text)) Else PConvertForm = Null
        Case "REAL"
            If IsNumeric(text) Then PConvertForm = CDbl(Val(text)) Else PConvertForm = Null
        Case Else
            PConvertForm = text
    End Select
End Function
