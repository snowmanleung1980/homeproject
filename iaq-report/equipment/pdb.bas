Attribute VB_Name = "pdb"
Option Explicit

'==========================================================
' Project List database helpers (IAQ.db)
' Windows x64 + Excel VBA7 64-bit ONLY
'
' Requires module: edb.bas
' No line-continuation characters are used.
'==========================================================

Public Function ProjectFieldMappings() As Collection

    Dim fields As New Collection

    fields.Add Array("quotation_no", "Quotation No.|Quotation No", "TEXT")
    fields.Add Array("tla_report_no", "TLA Report No.|TLA Report No", "TEXT")
    fields.Add Array("tla_dos_no", "TLA DOS. No.|TLA DOS No.|DOS No.", "TEXT")
    fields.Add Array("sgs_report_no", "SGS Report No.|SGS Report No", "TEXT")
    fields.Add Array("company", "Company (+ Contract No if any)|Company", "TEXT")
    fields.Add Array("contact_person", "Contact Person", "TEXT")
    fields.Add Array("telephone", "Telephone|Tel", "TEXT")
    fields.Add Array("email", "E-Mail|E-mail|Email", "TEXT")
    fields.Add Array("category", "Category", "TEXT")
    fields.Add Array("scope_type", "IAQ / IAQ Cert FS/ IAQ Cert RN / Others|Scope Type|Scope", "TEXT")
    fields.Add Array("site_premises", "Site / Premises|Site|Premises", "TEXT")
    fields.Add Array("measurement_date", "Measurement Date", "TEXT")
    fields.Add Array("status", "Status|Change Quo Status|約期", "TEXT")
    fields.Add Array("year", "Year", "INTEGER")
    fields.Add Array("source_team", "Source Team|Team", "TEXT")
    fields.Add Array("contract_amount", "Contract Amount", "REAL")
    fields.Add Array("project_amount", "Project Amount", "REAL")
    fields.Add Array("area_m2", "Area size (m2)|Area Size (m2)|Area", "REAL")
    fields.Add Array("primary_points", "Primary", "INTEGER")
    fields.Add Array("duplicate_points", "Duplicate", "INTEGER")
    fields.Add Array("oa_points", "OA", "INTEGER")
    fields.Add Array("fb_points", "FB", "INTEGER")
    fields.Add Array("total_points", "Total", "INTEGER")
    fields.Add Array("remark", "Remark|Remarks", "TEXT")

    Set ProjectFieldMappings = fields

End Function

Public Function NormalizeProjectKey(ByVal raw As String) As String

    Dim key As String

    key = Trim$(raw)
    If Len(key) = 0 Then Fail "Enter a Project Key first."

    NormalizeProjectKey = UCase$(key)

End Function

Public Function SuggestProjectKey(ByVal tlaReportNo As String, ByVal quotationNo As String, ByVal sgsReportNo As String) As String

    If Len(Trim$(tlaReportNo)) > 0 Then
        SuggestProjectKey = UCase$(Trim$(tlaReportNo))
        Exit Function
    End If

    If Len(Trim$(quotationNo)) > 0 Then
        SuggestProjectKey = UCase$(Trim$(quotationNo))
        Exit Function
    End If

    If Len(Trim$(sgsReportNo)) > 0 Then
        SuggestProjectKey = UCase$(Trim$(sgsReportNo))
        Exit Function
    End If

    Fail "Cannot build Project Key. Enter TLA Report No., Quotation No., or SGS Report No."

End Function

Public Function ProjectExists(ByVal projectKey As String) As Boolean

    Dim rows As Collection

    Set rows = QueryRows("SELECT project_id FROM project WHERE project_key = ?;", Array(projectKey))
    ProjectExists = (rows.Count >= 2)

End Function

Public Function ProjectHasRawFiles(ByVal projectKey As String) As Boolean

    Dim rows As Collection

    Set rows = QueryRows("SELECT COUNT(*) FROM raw_file r INNER JOIN project p ON p.project_id = r.project_id WHERE p.project_key = ? AND r.import_status <> 'DELETED';", Array(projectKey))

    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then
            If CLng(Val(CStr(rows(2)(0)))) > 0 Then ProjectHasRawFiles = True
        End If
    End If

End Function

Public Sub EnsureProjectSchema()

    Dim inTransaction As Boolean

    OpenDB DatabasePath()

    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    'Reuse unified schema creator in edb (private CreateSchema is not callable).
    'Create project/raw pieces here so Project macros work even before ENV_CreateDatabase.
    RunSQL "CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY NOT NULL,value TEXT,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"
    RunSQL "CREATE TABLE IF NOT EXISTS project (project_id INTEGER PRIMARY KEY AUTOINCREMENT,project_key TEXT NOT NULL UNIQUE,quotation_no TEXT,tla_report_no TEXT,tla_dos_no TEXT,sgs_report_no TEXT,company TEXT,contact_person TEXT,telephone TEXT,email TEXT,category TEXT,scope_type TEXT,site_premises TEXT,measurement_date TEXT,status TEXT NOT NULL DEFAULT 'PLANNED',year INTEGER,source_team TEXT,contract_amount REAL,project_amount REAL,area_m2 REAL,primary_points INTEGER,duplicate_points INTEGER,oa_points INTEGER,fb_points INTEGER,total_points INTEGER,remark TEXT,record_status TEXT NOT NULL DEFAULT 'ACTIVE',source_sheet TEXT,source_row INTEGER,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"
    RunSQL "CREATE TABLE IF NOT EXISTS raw_file (raw_file_id INTEGER PRIMARY KEY AUTOINCREMENT,file_name TEXT NOT NULL,original_path TEXT,stored_path TEXT,equipment_short_id TEXT,equipment_no TEXT,logging_date TEXT,parameter TEXT,format_family TEXT,project_id INTEGER,file_size INTEGER,file_sha256 TEXT,row_count INTEGER,import_status TEXT NOT NULL DEFAULT 'REGISTERED',parse_notes TEXT,notes TEXT,imported_by TEXT,imported_at TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(project_id) REFERENCES project(project_id),FOREIGN KEY(equipment_no) REFERENCES equipment(equipment_no),UNIQUE(file_name,logging_date,equipment_short_id));"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_key ON project(project_key);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_company ON project(company);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_status ON project(status);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_year ON project(year);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_quotation ON project(quotation_no);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_record_status ON project(record_status);"
    RunSQL "CREATE VIEW IF NOT EXISTS vw_active_project AS SELECT * FROM project WHERE record_status='ACTIVE';"
    RunSQL "INSERT OR IGNORE INTO schema_meta(key,value,updated_at) VALUES ('schema_name','IAQ',datetime('now'));"
    RunSQL "INSERT OR IGNORE INTO schema_meta(key,value,updated_at) VALUES ('schema_version','1',datetime('now'));"

    RunSQL "COMMIT;"
    inTransaction = False

    CloseDB
    Exit Sub

End Sub

Public Sub Project_SyncFromManualWorkbook(Optional ByVal quiet As Boolean = False)

    Dim path As String
    Dim wb As Workbook
    Dim ws As Worksheet
    Dim dialog As FileDialog
    Dim processed As Long
    Dim skipped As Long
    Dim sheetCount As Long
    Dim inTransaction As Boolean
    Dim message As String
    Dim backupFolder As String
    Dim backupPath As String

    On Error GoTo Failed

    path = ThisWorkbook.Path & Application.PathSeparator & "Project List.xlsm"
    If Len(Dir$(path)) = 0 Then
        Set dialog = Application.FileDialog(msoFileDialogFilePicker)
        dialog.AllowMultiSelect = False
        dialog.Title = "Select colleague Project List.xlsm"
        dialog.Filters.Clear
        dialog.Filters.Add "Excel macro workbook", "*.xlsm"
        If dialog.Show <> -1 Then Exit Sub
        path = CStr(dialog.SelectedItems(1))
    End If

    If MsgBox("Seed/overlay projects from manual Excel into IAQ.db?" & vbCrLf & vbCrLf & path & vbCrLf & vbCrLf & "Existing project_key rows will be updated. Rows absent from Excel are NOT deleted.", vbYesNo + vbQuestion, "Project Sync") <> vbYes Then Exit Sub

    backupFolder = ThisWorkbook.Path & Application.PathSeparator & "backup"
    If Len(Dir$(backupFolder, vbDirectory)) = 0 Then MkDir backupFolder
    backupPath = backupFolder & Application.PathSeparator & "IAQ_" & Format$(Now, "yyyymmdd_hhnnss") & ".db"
    If Len(Dir$(DatabasePath())) > 0 Then FileCopy DatabasePath(), backupPath

    EnsureProjectSchema
    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    Set wb = Application.Workbooks.Open(path, ReadOnly:=True, UpdateLinks:=0)

    For Each ws In wb.Worksheets
        If IsProjectSourceSheet(ws.Name) Then
            sheetCount = sheetCount + 1
            SyncProjectSheet ws, processed, skipped
        End If
    Next ws

    RunSQL "INSERT INTO import_log(workbook_name,database_path,records_processed,records_failed,imported_by,result,import_completed_at) VALUES (?,?,?,?,?,'Completed',datetime('now'));", Array(wb.Name, DatabasePath(), processed, 0, Environ$("Username"))

    RunSQL "COMMIT;"
    inTransaction = False

    wb.Close False
    Set wb = Nothing
    CloseDB

    message = "Project sync completed." & vbCrLf & "Sheets scanned: " & sheetCount & vbCrLf & "Projects upserted: " & processed & vbCrLf & "Rows skipped: " & skipped & vbCrLf & "Backup: " & backupPath
    If Not quiet Then MsgBox message, vbInformation, "Project Sync"
    Exit Sub

Failed:
    message = Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    If Not wb Is Nothing Then wb.Close False
    CloseDB
    On Error GoTo 0
    If Not quiet Then MsgBox "Project sync failed." & vbCrLf & vbCrLf & message, vbCritical, "Project Sync Failed"

End Sub

Private Function IsProjectSourceSheet(ByVal sheetName As String) As Boolean

    Dim upperName As String

    upperName = UCase$(sheetName)
    If InStr(1, upperName, "_PROJECT_", vbTextCompare) > 0 Then
        IsProjectSourceSheet = True
        Exit Function
    End If
    If upperName Like "*PROJECT*20*" Then IsProjectSourceSheet = True

End Function

Private Sub SyncProjectSheet(ByVal ws As Worksheet, ByRef processed As Long, ByRef skipped As Long)

    Dim headers As Object
    Dim headerRow As Long
    Dim lastRow As Long
    Dim rowNumber As Long
    Dim yearValue As Variant
    Dim team As String
    Dim quotationNo As String
    Dim tlaReportNo As String
    Dim tlaDosNo As String
    Dim sgsReportNo As String
    Dim company As String
    Dim contactPerson As String
    Dim telephone As String
    Dim email As String
    Dim category As String
    Dim scopeType As String
    Dim sitePremises As String
    Dim measurementDate As String
    Dim statusValue As String
    Dim projectKey As String
    Dim contractAmount As Variant
    Dim projectAmount As Variant
    Dim areaM2 As Variant
    Dim sql As String

    headerRow = FindProjectHeaderRow(ws)
    If headerRow = 0 Then Exit Sub

    Set headers = HeaderMap(ws, headerRow)
    yearValue = GuessYearFromSheetName(ws.Name)
    team = GuessTeamFromSheetName(ws.Name)

    lastRow = ws.Cells(ws.Rows.Count, 1).End(xlUp).Row
    If ws.Cells(ws.Rows.Count, 2).End(xlUp).Row > lastRow Then lastRow = ws.Cells(ws.Rows.Count, 2).End(xlUp).Row
    If ws.Cells(ws.Rows.Count, 3).End(xlUp).Row > lastRow Then lastRow = ws.Cells(ws.Rows.Count, 3).End(xlUp).Row
    If ws.Cells(ws.Rows.Count, 7).End(xlUp).Row > lastRow Then lastRow = ws.Cells(ws.Rows.Count, 7).End(xlUp).Row

    For rowNumber = headerRow + 1 To lastRow
        quotationNo = ProjectCellText(ws, headers, rowNumber, "Quotation No.|Quotation No")
        tlaReportNo = ProjectCellText(ws, headers, rowNumber, "TLA Report No.|TLA Report No")
        tlaDosNo = ProjectCellText(ws, headers, rowNumber, "TLA DOS. No.|TLA DOS No.|DOS No.")
        sgsReportNo = ProjectCellText(ws, headers, rowNumber, "SGS Report No.|SGS Report No")
        company = ProjectCellText(ws, headers, rowNumber, "Company (+ Contract No if any)|Company")
        contactPerson = ProjectCellText(ws, headers, rowNumber, "Contact Person")
        telephone = ProjectCellText(ws, headers, rowNumber, "Telephone|Tel")
        email = ProjectCellText(ws, headers, rowNumber, "E-Mail|E-mail|Email")
        category = ProjectCellText(ws, headers, rowNumber, "Category")
        scopeType = ProjectCellText(ws, headers, rowNumber, "IAQ / IAQ Cert FS/ IAQ Cert RN / Others|Scope Type|Scope")
        sitePremises = ProjectCellText(ws, headers, rowNumber, "Site / Premises|Site|Premises")
        measurementDate = ProjectCellText(ws, headers, rowNumber, "Measurement Date")
        statusValue = ProjectCellText(ws, headers, rowNumber, "Status|Change Quo Status|約期")
        contractAmount = ProjectCellNumber(ws, headers, rowNumber, "Contract Amount")
        projectAmount = ProjectCellNumber(ws, headers, rowNumber, "Project Amount")
        areaM2 = ProjectCellNumber(ws, headers, rowNumber, "Area size (m2)|Area Size (m2)|Area")

        If Len(tlaReportNo) > 0 Then
            projectKey = UCase$(tlaReportNo)
        ElseIf Len(quotationNo) > 0 Then
            projectKey = UCase$(quotationNo)
        ElseIf Len(sgsReportNo) > 0 Then
            projectKey = UCase$(sgsReportNo)
        Else
            If Len(company) > 0 Or Len(sitePremises) > 0 Then skipped = skipped + 1
            GoTo NextRow
        End If

        If Len(statusValue) = 0 Then statusValue = "PLANNED"

        sql = "INSERT INTO project(project_key,quotation_no,tla_report_no,tla_dos_no,sgs_report_no,company,contact_person,telephone,email,category,scope_type,site_premises,measurement_date,status,year,source_team,contract_amount,project_amount,area_m2,record_status,source_sheet,source_row,updated_at) "
        sql = sql & "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,datetime('now')) "
        sql = sql & "ON CONFLICT(project_key) DO UPDATE SET quotation_no=excluded.quotation_no,tla_report_no=excluded.tla_report_no,tla_dos_no=excluded.tla_dos_no,sgs_report_no=excluded.sgs_report_no,"
        sql = sql & "company=excluded.company,contact_person=excluded.contact_person,telephone=excluded.telephone,email=excluded.email,category=excluded.category,scope_type=excluded.scope_type,"
        sql = sql & "site_premises=excluded.site_premises,measurement_date=excluded.measurement_date,status=excluded.status,year=excluded.year,source_team=excluded.source_team,"
        sql = sql & "contract_amount=excluded.contract_amount,project_amount=excluded.project_amount,area_m2=excluded.area_m2,source_sheet=excluded.source_sheet,source_row=excluded.source_row,updated_at=datetime('now');"
        RunSQL sql, Array(projectKey, NullIfEmpty(quotationNo), NullIfEmpty(tlaReportNo), NullIfEmpty(tlaDosNo), NullIfEmpty(sgsReportNo), NullIfEmpty(company), NullIfEmpty(contactPerson), NullIfEmpty(telephone), NullIfEmpty(email), NullIfEmpty(category), NullIfEmpty(scopeType), NullIfEmpty(sitePremises), NullIfEmpty(measurementDate), statusValue, yearValue, NullIfEmpty(team), contractAmount, projectAmount, areaM2, ws.Name, rowNumber)

        processed = processed + 1
NextRow:
    Next rowNumber

End Sub

Private Function FindProjectHeaderRow(ByVal ws As Worksheet) As Long

    Dim r As Long
    Dim c As Long
    Dim text As String

    For r = 1 To 10
        For c = 1 To 20
            text = NormalizeHeader(ws.Cells(r, c).Value2)
            If text = "QUOTATION NO" Or text = "QUOTATION NO." Or text = "COMPANY" Or text = "COMPANY (+ CONTRACT NO IF ANY)" Then
                FindProjectHeaderRow = r
                Exit Function
            End If
        Next c
    Next r

End Function

Private Function GuessYearFromSheetName(ByVal sheetName As String) As Variant

    Dim i As Long
    Dim token As String

    For i = 2000 To 2099
        token = CStr(i)
        If InStr(1, sheetName, token, vbTextCompare) > 0 Then
            GuessYearFromSheetName = i
            Exit Function
        End If
    Next i

    GuessYearFromSheetName = Null

End Function

Private Function GuessTeamFromSheetName(ByVal sheetName As String) As String

    Dim upperName As String

    upperName = UCase$(sheetName)
    If InStr(1, upperName, "TLA", vbTextCompare) > 0 Then
        GuessTeamFromSheetName = "TLA"
    ElseIf InStr(1, upperName, "EHS", vbTextCompare) > 0 Then
        GuessTeamFromSheetName = "EHS"
    Else
        GuessTeamFromSheetName = "OTHER"
    End If

End Function

Private Function ProjectCellText(ByVal ws As Worksheet, ByVal headers As Object, ByVal rowNumber As Long, ByVal aliases As String) As String

    Dim col As Long
    Dim value As Variant

    col = FindColumn(headers, aliases)
    If col = 0 Then Exit Function
    value = ws.Cells(rowNumber, col).Value2
    If IsError(value) Or IsEmpty(value) Or IsNull(value) Then Exit Function
    ProjectCellText = Trim$(CStr(value))

End Function

Private Function ProjectCellNumber(ByVal ws As Worksheet, ByVal headers As Object, ByVal rowNumber As Long, ByVal aliases As String) As Variant

    Dim text As String

    text = ProjectCellText(ws, headers, rowNumber, aliases)
    If Len(text) = 0 Then
        ProjectCellNumber = Null
    ElseIf IsNumeric(text) Then
        ProjectCellNumber = CDbl(Val(text))
    Else
        ProjectCellNumber = Null
    End If

End Function

Private Function NullIfEmpty(ByVal text As String) As Variant

    If Len(Trim$(text)) = 0 Then
        NullIfEmpty = Null
    Else
        NullIfEmpty = text
    End If

End Function
