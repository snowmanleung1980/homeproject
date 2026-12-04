Attribute VB_Name = "edb"
Option Explicit

'==========================================================
' IAQ SQLite engine (equipment + project + raw registry)
' Windows x64 + Excel VBA7 64-bit ONLY
'
' Required file:
'   sqlite3.dll (Windows x64)
'
' Place sqlite3.dll beside this workbook.
' Unified database file: IAQ.db
' Legacy ENV_Equipment.db may remain as a rollback copy.
'
' Public macros:
'   ENV_TestSQLiteConnection
'   ENV_CreateDatabase
'   ENV_UpdateAllRecords
'   ENV_SyncFromManualWorkbook
'   ENV_QueryEquipment
'
' No ODBC, no ADO, no StdCall wrapper required by this module.
' No line-continuation characters are used.
'==========================================================

Private Const DB_FILE As String = "IAQ.db"
Private Const SQLITE_ROW As Long = 100
Private Const SQLITE_DONE As Long = 101

Private mDB As LongPtr
Private mDLL As LongPtr
Private mContext As String

'---------------- Windows API ----------------

Private Declare PtrSafe Function LoadLibraryExW Lib "kernel32" (ByVal fileName As LongPtr, ByVal reserved As LongPtr, ByVal flags As Long) As LongPtr
Private Declare PtrSafe Function GetLastError Lib "kernel32" () As Long
Private Declare PtrSafe Function lstrlenW Lib "kernel32" (ByVal textPointer As LongPtr) As Long
Private Declare PtrSafe Sub CopyMemory Lib "kernel32" Alias "RtlMoveMemory" (ByVal destination As LongPtr, ByVal source As LongPtr, ByVal byteCount As LongPtr)

'---------------- SQLite API ----------------

Private Declare PtrSafe Function sqlite3_open16 Lib "sqlite3.dll" (ByVal fileName As LongPtr, ByRef db As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_close Lib "sqlite3.dll" (ByVal db As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_busy_timeout Lib "sqlite3.dll" (ByVal db As LongPtr, ByVal milliseconds As Long) As Long
Private Declare PtrSafe Function sqlite3_errmsg16 Lib "sqlite3.dll" (ByVal db As LongPtr) As LongPtr
Private Declare PtrSafe Function sqlite3_prepare16_v2 Lib "sqlite3.dll" (ByVal db As LongPtr, ByVal sql As LongPtr, ByVal byteCount As Long, ByRef statement As LongPtr, ByVal tail As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_step Lib "sqlite3.dll" (ByVal statement As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_finalize Lib "sqlite3.dll" (ByVal statement As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_bind_null Lib "sqlite3.dll" (ByVal statement As LongPtr, ByVal parameterIndex As Long) As Long
Private Declare PtrSafe Function sqlite3_bind_text16 Lib "sqlite3.dll" (ByVal statement As LongPtr, ByVal parameterIndex As Long, ByVal textPointer As LongPtr, ByVal byteCount As Long, ByVal destructor As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_bind_double Lib "sqlite3.dll" (ByVal statement As LongPtr, ByVal parameterIndex As Long, ByVal numberValue As Double) As Long
Private Declare PtrSafe Function sqlite3_column_count Lib "sqlite3.dll" (ByVal statement As LongPtr) As Long
Private Declare PtrSafe Function sqlite3_column_name16 Lib "sqlite3.dll" (ByVal statement As LongPtr, ByVal columnIndex As Long) As LongPtr
Private Declare PtrSafe Function sqlite3_column_text16 Lib "sqlite3.dll" (ByVal statement As LongPtr, ByVal columnIndex As Long) As LongPtr
Private Declare PtrSafe Function sqlite3_column_type Lib "sqlite3.dll" (ByVal statement As LongPtr, ByVal columnIndex As Long) As Long

'==========================================================
' Public macros
'==========================================================

Public Sub ENV_TestSQLiteConnection()

    Dim message As String

    On Error GoTo Failed

    mContext = "Testing SQLite connection"
    OpenDB ":memory:"

    RunSQL "CREATE TABLE connection_test (test_value TEXT);"
    RunSQL "INSERT INTO connection_test(test_value) VALUES (?);", Array("Excel SQLite connection successful")

    CloseDB

    MsgBox "SQLite connection successful." & vbCrLf & "The x64 DLL loaded correctly." & vbCrLf & "No equipment records were changed.", vbInformation, "SQLite Test"
    Exit Sub

Failed:
    message = Err.Description
    CloseDB
    MsgBox message, vbCritical, "SQLite Test Failed"

End Sub

Public Sub ENV_CreateDatabase()

    Dim message As String
    Dim inTransaction As Boolean

    On Error GoTo Failed

    mContext = "Creating database structure"
    OpenDB DatabasePath()

    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    CreateSchema

    RunSQL "COMMIT;"
    inTransaction = False

    CloseDB

    MsgBox "Database structure is ready:" & vbCrLf & DatabasePath(), vbInformation, "SQLite Database"
    Exit Sub

Failed:
    message = Err.Description

    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    On Error GoTo 0

    MsgBox message, vbCritical, "Create Database Failed"

End Sub

Public Sub ENV_UpdateAllRecords()

    Dim mappings As Collection
    Dim seen As Object
    Dim processed As Long
    Dim skipped As Long
    Dim inTransaction As Boolean
    Dim message As String
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean
    Dim oldStatus As Variant

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    oldStatus = Application.StatusBar

    On Error GoTo Failed

    mContext = "Checking workbook"

    RequireSheet "Equip_List"
    RequireSheet "Suspended"

    If MsgBox("Update Equip_List and Suspended to SQLite?" & vbCrLf & vbCrLf & "Existing equipment records will be updated." & vbCrLf & "Blank mapped cells will clear database values." & vbCrLf & "Missing columns will NOT clear database values." & vbCrLf & "Equipment absent from Excel will NOT be deleted." & vbCrLf & vbCrLf & DatabasePath(), vbYesNo + vbQuestion, "Confirm SQLite Update") <> vbYes Then Exit Sub

    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set mappings = FieldMappings()
    Set seen = CreateObject("Scripting.Dictionary")
    seen.CompareMode = vbTextCompare

    OpenDB DatabasePath()

    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    CreateSchema

    SyncSheet ThisWorkbook, "Equip_List", "ACTIVE", mappings, seen, processed, skipped
    SyncSheet ThisWorkbook, "Suspended", "SUSPENDED", mappings, seen, processed, skipped

    mContext = "Writing import log"

    RunSQL "INSERT INTO import_log(workbook_name, records_processed, records_failed, imported_by, result, import_completed_at) VALUES (?, ?, 0, ?, 'Completed', datetime('now'));", Array(ThisWorkbook.Name, processed, Environ$("Username"))

    RunSQL "COMMIT;"
    inTransaction = False

    CloseDB

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    Application.StatusBar = oldStatus

    MsgBox "Update completed." & vbCrLf & vbCrLf & "Equipment records processed: " & processed & vbCrLf & "Non-equipment rows skipped: " & skipped & vbCrLf & vbCrLf & DatabasePath(), vbInformation, "SQLite Update"
    Exit Sub

Failed:
    message = "Context: " & mContext & vbCrLf & vbCrLf & Err.Description

    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    CloseDB
    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    Application.StatusBar = oldStatus
    On Error GoTo 0

    MsgBox "Update failed. The transaction was not committed." & vbCrLf & vbCrLf & message, vbCritical, "SQLite Update Failed"

End Sub

Public Sub ENV_SyncFromManualWorkbook(Optional ByVal quiet As Boolean = False)

    Dim path As String
    Dim wb As Workbook
    Dim dialog As FileDialog
    Dim mappings As Collection
    Dim seen As Object
    Dim processed As Long
    Dim skipped As Long
    Dim inTransaction As Boolean
    Dim message As String
    Dim backupFolder As String
    Dim backupPath As String
    Dim oldEvents As Boolean
    Dim oldScreen As Boolean
    Dim oldStatus As Variant

    oldEvents = Application.EnableEvents
    oldScreen = Application.ScreenUpdating
    oldStatus = Application.StatusBar

    On Error GoTo Failed

    path = ThisWorkbook.Path & Application.PathSeparator & "ENV Equipment List.xlsm"
    If Len(Dir$(path)) = 0 Then
        Set dialog = Application.FileDialog(msoFileDialogFilePicker)
        dialog.AllowMultiSelect = False
        dialog.Title = "Select colleague ENV Equipment List.xlsm"
        dialog.Filters.Clear
        dialog.Filters.Add "Excel macro workbook", "*.xlsm"
        If dialog.Show <> -1 Then Exit Sub
        path = CStr(dialog.SelectedItems(1))
    End If

    If MsgBox("Seed/overlay equipment from manual Excel into IAQ.db?" & vbCrLf & vbCrLf & path & vbCrLf & vbCrLf & "Existing equipment records will be updated." & vbCrLf & "Blank mapped cells will clear database values." & vbCrLf & "Equipment absent from Excel will NOT be deleted.", vbYesNo + vbQuestion, "Equipment Sync") <> vbYes Then Exit Sub

    backupFolder = ArchiveDbFolder()
    If Len(Dir$(backupFolder, vbDirectory)) = 0 Then MkDir backupFolder
    backupPath = backupFolder & Application.PathSeparator & "IAQ_" & Format$(Now, "yyyymmdd_hhnnss") & ".db"
    If Len(Dir$(DatabasePath())) > 0 Then FileCopy DatabasePath(), backupPath

    Application.EnableEvents = False
    Application.ScreenUpdating = False

    Set mappings = FieldMappings()
    Set seen = CreateObject("Scripting.Dictionary")
    seen.CompareMode = vbTextCompare

    Set wb = Application.Workbooks.Open(path, ReadOnly:=True, UpdateLinks:=0)
    RequireSheetInWorkbook wb, "Equip_List"
    RequireSheetInWorkbook wb, "Suspended"

    OpenDB DatabasePath()
    RunSQL "BEGIN IMMEDIATE;"
    inTransaction = True

    CreateSchema

    SyncSheet wb, "Equip_List", "ACTIVE", mappings, seen, processed, skipped
    SyncSheet wb, "Suspended", "SUSPENDED", mappings, seen, processed, skipped

    RunSQL "INSERT INTO import_log(workbook_name,database_path,records_processed,records_failed,imported_by,result,import_completed_at) VALUES (?,?,?,?,?,'Completed',datetime('now'));", Array(wb.Name, DatabasePath(), processed, 0, Environ$("Username"))

    RunSQL "COMMIT;"
    inTransaction = False

    wb.Close False
    Set wb = Nothing
    CloseDB

    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    Application.StatusBar = oldStatus

    message = "Equipment sync completed." & vbCrLf & "Records processed: " & processed & vbCrLf & "Rows skipped: " & skipped & vbCrLf & "Backup: " & backupPath
    If Not quiet Then MsgBox message, vbInformation, "Equipment Sync"
    Exit Sub

Failed:
    message = "Context: " & mContext & vbCrLf & vbCrLf & Err.Description
    On Error Resume Next
    If inTransaction Then RunSQL "ROLLBACK;"
    If Not wb Is Nothing Then wb.Close False
    CloseDB
    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    Application.StatusBar = oldStatus
    On Error GoTo 0
    If Not quiet Then MsgBox "Equipment sync failed." & vbCrLf & vbCrLf & message, vbCritical, "Equipment Sync Failed"

End Sub

Public Sub ENV_QueryEquipment()

    Dim statement As LongPtr
    Dim ws As Worksheet
    Dim sql As String
    Dim rc As Long
    Dim rowNumber As Long
    Dim columnNumber As Long
    Dim columnCount As Long
    Dim message As String
    Dim sheetName As String

    On Error GoTo Failed

    mContext = "Querying equipment"

    If Len(Dir$(DatabasePath())) = 0 Then Fail "Database does not exist. Run ENV_UpdateAllRecords first."

    OpenDB DatabasePath()

    sql = "SELECT * FROM equipment ORDER BY equipment_no;"
    statement = PrepareSQL(sql)

    sheetName = "DB_" & Format$(Now, "yymmdd_hhnnss")
    Set ws = ThisWorkbook.Worksheets.Add(After:=ThisWorkbook.Worksheets(ThisWorkbook.Worksheets.Count))
    ws.Name = sheetName

    columnCount = sqlite3_column_count(statement)

    For columnNumber = 0 To columnCount - 1
        ws.Cells(1, columnNumber + 1).Value2 = ReadPointer(sqlite3_column_name16(statement, columnNumber))
    Next columnNumber

    rowNumber = 2
    rc = sqlite3_step(statement)

    Do While rc = SQLITE_ROW

        If rowNumber > ws.Rows.Count Then Fail "The query exceeds the Excel worksheet row limit."

        For columnNumber = 0 To columnCount - 1
            If sqlite3_column_type(statement, columnNumber) <> 5 Then
                ws.Cells(rowNumber, columnNumber + 1).NumberFormat = "@"
                ws.Cells(rowNumber, columnNumber + 1).Value2 = ReadPointer(sqlite3_column_text16(statement, columnNumber))
            End If
        Next columnNumber

        rowNumber = rowNumber + 1
        rc = sqlite3_step(statement)

    Loop

    If rc <> SQLITE_DONE Then Fail DBError()

    sqlite3_finalize statement
    statement = 0

    CloseDB

    ws.Rows(1).Font.Bold = True
    ws.Range(ws.Cells(1, 1), ws.Cells(rowNumber - 1, columnCount)).AutoFilter
    ws.UsedRange.Columns.AutoFit

    MsgBox "Query completed." & vbCrLf & "Records: " & rowNumber - 2 & vbCrLf & "New sheet: " & ws.Name, vbInformation, "SQLite Query"
    Exit Sub

Failed:
    message = Err.Description

    On Error Resume Next
    If statement <> 0 Then sqlite3_finalize statement
    CloseDB
    On Error GoTo 0

    MsgBox message, vbCritical, "SQLite Query Failed"

End Sub

'==========================================================
' Database engine
'==========================================================

Public Function DatabasePath() As String

    If Len(ThisWorkbook.Path) = 0 Then Fail "Save this workbook as an XLSM file first."

    If InStr(1, ThisWorkbook.Path, "://", vbTextCompare) > 0 Then Fail "Use a local Windows folder, not an HTTP or SharePoint URL."

    DatabasePath = ThisWorkbook.Path & Application.PathSeparator & DB_FILE

End Function

Public Function ArchiveDbFolder() As String

    Dim root As String
    Dim archive As String
    Dim dbFolder As String

    root = ThisWorkbook.Path
    archive = root & Application.PathSeparator & "_archive"
    dbFolder = archive & Application.PathSeparator & "db"

    If Len(Dir$(archive, vbDirectory)) = 0 Then MkDir archive
    If Len(Dir$(dbFolder, vbDirectory)) = 0 Then MkDir dbFolder

    ArchiveDbFolder = dbFolder

End Function

Private Sub LoadSQLite()

    Dim path As String
    Dim windowsError As Long

    If mDLL <> 0 Then Exit Sub

    path = ThisWorkbook.Path & Application.PathSeparator & "sqlite3.dll"

    If Len(Dir$(path)) = 0 Then Fail "sqlite3.dll was not found beside the workbook:" & vbCrLf & path

    mDLL = LoadLibraryExW(StrPtr(path), 0, 8)

    If mDLL = 0 Then
        windowsError = GetLastError()
        Fail "Cannot load sqlite3.dll. Windows error: " & windowsError & vbCrLf & "Use the Windows x64 DLL. Company security policies may also block DLL loading."
    End If

    'Keep the DLL loaded for this Excel session.
    'Do not FreeLibrary while VBA may cache declared API addresses.

End Sub

Public Sub OpenDB(ByVal path As String)

    Dim rc As Long

    If Len(ThisWorkbook.Path) = 0 Then Fail "Save the workbook first."

    LoadSQLite
    CloseDB

    rc = sqlite3_open16(StrPtr(path), mDB)
    If rc <> 0 Then Fail "Cannot open database: " & DBError()

    rc = sqlite3_busy_timeout(mDB, 10000)
    If rc <> 0 Then Fail DBError()

    RunSQL "PRAGMA foreign_keys = ON;"

End Sub

Public Sub CloseDB()

    Dim rc As Long

    If mDB = 0 Then Exit Sub

    rc = sqlite3_close(mDB)
    If rc = 0 Then mDB = 0

End Sub

Public Function PrepareSQL(ByVal sql As String) As LongPtr

    Dim statement As LongPtr
    Dim rc As Long
    Dim message As String

    rc = sqlite3_prepare16_v2(mDB, StrPtr(sql), -1, statement, 0)

    If rc <> 0 Then
        message = DBError()
        If statement <> 0 Then sqlite3_finalize statement
        Fail message & vbCrLf & "SQL: " & Left$(sql, 500)
    End If

    If statement = 0 Then Fail "The SQL statement is empty."

    PrepareSQL = statement

End Function

Public Sub RunSQL(ByVal sql As String, Optional ByVal values As Variant)

    Dim statement As LongPtr
    Dim rc As Long
    Dim i As Long
    Dim parameterIndex As Long
    Dim message As String

    On Error GoTo Failed

    statement = PrepareSQL(sql)

    If Not IsMissing(values) Then
        parameterIndex = 1
        For i = LBound(values) To UBound(values)
            BindValue statement, parameterIndex, values(i)
            parameterIndex = parameterIndex + 1
        Next i
    End If

    rc = sqlite3_step(statement)

    Do While rc = SQLITE_ROW
        rc = sqlite3_step(statement)
    Loop

    If rc <> SQLITE_DONE Then Fail DBError()

    rc = sqlite3_finalize(statement)
    statement = 0

    If rc <> 0 Then Fail DBError()

    Exit Sub

Failed:
    message = Err.Description

    On Error Resume Next
    If statement <> 0 Then sqlite3_finalize statement
    On Error GoTo 0

    Fail message

End Sub

Private Sub BindValue(ByVal statement As LongPtr, ByVal parameterIndex As Long, ByVal value As Variant)

    Dim rc As Long
    Dim text As String

    If IsNull(value) Or IsEmpty(value) Then
        rc = sqlite3_bind_null(statement, parameterIndex)
    ElseIf VarType(value) = vbString Then
        text = CStr(value)
        If Len(text) = 0 Then
            rc = sqlite3_bind_null(statement, parameterIndex)
        Else
            rc = sqlite3_bind_text16(statement, parameterIndex, StrPtr(text), LenB(text), CLngPtr(-1))
        End If
    ElseIf IsNumeric(value) Then
        rc = sqlite3_bind_double(statement, parameterIndex, CDbl(value))
    Else
        text = CStr(value)
        rc = sqlite3_bind_text16(statement, parameterIndex, StrPtr(text), LenB(text), CLngPtr(-1))
    End If

    If rc <> 0 Then Fail DBError()

End Sub

Public Function ReadPointer(ByVal pointer As LongPtr) As String

    Dim length As Long
    Dim text As String

    If pointer = 0 Then Exit Function

    length = lstrlenW(pointer)
    If length = 0 Then Exit Function

    text = String$(length, vbNullChar)
    CopyMemory StrPtr(text), pointer, CLngPtr(length) * 2

    ReadPointer = text

End Function

Public Function DBError() As String

    If mDB = 0 Then
        DBError = "SQLite database is not open."
    Else
        DBError = ReadPointer(sqlite3_errmsg16(mDB))
    End If

End Function

Public Sub Fail(ByVal message As String)

    Err.Raise vbObjectError + 2400, "ENV SQLite", message

End Sub

'==========================================================
' Field mapping
'
' Each item:
'   database column, Excel header aliases, data kind
'
' Header aliases are separated by |
'==========================================================

Public Function FieldMappings() As Collection

    Dim fields As New Collection

    fields.Add Array("department", "Department", "TEXT")
    fields.Add Array("equipment_description", "Equipment Description|Description", "TEXT")
    fields.Add Array("manufacturer", "Manufacturer", "TEXT")
    fields.Add Array("type_model", "Type/Model|Model|Type Model", "TEXT")
    fields.Add Array("serial_number", "Serial Namber|Serial Number|Serial No.", "TEXT")
    fields.Add Array("current_condition", "Current Condition|Condition", "TEXT")
    fields.Add Array("application_of_use", "Application of Use|Application", "TEXT")
    fields.Add Array("current_location", "Current Location|Location", "TEXT")
    fields.Add Array("full_calibration_interval_months", "Full Calibration Interval (months)|Full Calibration Interval", "INTEGER")
    fields.Add Array("point_calibration_interval_months", "Point Calibration Interval (months)|Point Calibration Interval", "INTEGER")
    fields.Add Array("calibration_method", "Internal / External Calibration|Calibration Method", "TEXT")
    fields.Add Array("resolution", "Resolution", "TEXT")
    fields.Add Array("maintenance_details", "Maintenance, Modification or Repair Details|Maintenance Details", "TEXT")
    fields.Add Array("full_calibration_date", "Full Cal. Date|Full Calibration Date", "DATE")
    fields.Add Array("next_full_calibration_date", "Next Calibration Date (Full Cal.)|Next Full Calibration Date", "DATE")
    fields.Add Array("point_calibration_date", "Point Cal. Date|Point Calibration Date", "DATE")
    fields.Add Array("next_point_calibration_date", "Next Calibration Date (Point Check)|Next Point Calibration Date", "DATE")
    fields.Add Array("overdue_status", "Overdue", "TEXT")
    fields.Add Array("remark", "Remark|Remarks", "TEXT")
    fields.Add Array("calibration_record_form", "Calibration Record Form", "TEXT")
    fields.Add Array("sgs_equipment", "SGS Equipment", "TEXT")
    fields.Add Array("hoklas_report", "HOKLAS Report (Full Calibration) (Y/N)|HOKLAS Report", "TEXT")
    fields.Add Array("statement_of_conformity", "Statement of Conformity", "TEXT")
    fields.Add Array("supplier_name", "Supplier's Name|Supplier Name|Supplier", "TEXT")
    fields.Add Array("purchase_number", "Purchase Number|Purchase No.", "TEXT")
    fields.Add Array("purchase_date", "Date of Purchased|Purchase Date", "DATE")
    fields.Add Array("purchase_cost", "Cost when purchased|Purchase Cost", "REAL")
    fields.Add Array("purchase_cost_original", "Cost when purchased|Purchase Cost", "TEXT")
    fields.Add Array("received_condition", "Received Condition", "TEXT")
    fields.Add Array("date_received", "Date Received", "DATE")
    fields.Add Array("date_in_service", "Date in Services|Date in Service", "DATE")
    fields.Add Array("tag_number", "TAG_Number|Tag Number", "TEXT")

    Set FieldMappings = fields

End Function

'==========================================================
' Database schema
'==========================================================

Private Sub CreateSchema()

    Dim fields As Collection
    Dim field As Variant
    Dim sql As String
    Dim kind As String

    Set fields = FieldMappings()

    sql = "CREATE TABLE IF NOT EXISTS equipment (equipment_no TEXT PRIMARY KEY NOT NULL"

    For Each field In fields
        kind = CStr(field(2))
        If kind = "DATE" Then kind = "TEXT"
        sql = sql & "," & CStr(field(0)) & " " & kind
    Next field

    sql = sql & ",record_status TEXT NOT NULL DEFAULT 'ACTIVE'"
    sql = sql & ",source_sheet TEXT,source_row INTEGER"
    sql = sql & ",created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP"
    sql = sql & ",updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"

    RunSQL sql

    'Add missing mapped columns to an earlier equipment table.
    EnsureEquipmentColumns fields

    RunSQL "CREATE TABLE IF NOT EXISTS calibration_requirement (requirement_id INTEGER PRIMARY KEY AUTOINCREMENT,equipment_no TEXT NOT NULL,requirement_sequence INTEGER NOT NULL,calibration_requirement TEXT,calibration_interval TEXT,calibration_by TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(equipment_no,requirement_sequence),FOREIGN KEY(equipment_no) REFERENCES equipment(equipment_no) ON UPDATE CASCADE ON DELETE CASCADE);"

    RunSQL "CREATE TABLE IF NOT EXISTS calibration_history (calibration_id INTEGER PRIMARY KEY AUTOINCREMENT,equipment_no TEXT NOT NULL,calibration_type TEXT NOT NULL,calibration_date TEXT,next_due_date TEXT,calibrated_by TEXT,calibration_company TEXT,certificate_number TEXT,certificate_path TEXT,hoklas_report TEXT,statement_of_conformity TEXT,result TEXT,remark TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(equipment_no) REFERENCES equipment(equipment_no));"

    RunSQL "CREATE TABLE IF NOT EXISTS import_log (import_id INTEGER PRIMARY KEY AUTOINCREMENT,workbook_name TEXT,database_path TEXT,import_started_at TEXT,import_completed_at TEXT,records_processed INTEGER DEFAULT 0,records_failed INTEGER DEFAULT 0,imported_by TEXT,result TEXT,error_message TEXT);"

    RunSQL "CREATE TABLE IF NOT EXISTS equipment_excel_raw (equipment_no TEXT NOT NULL,source_sheet TEXT NOT NULL,column_number INTEGER NOT NULL,header_text TEXT,value_text TEXT,PRIMARY KEY(equipment_no,column_number),FOREIGN KEY(equipment_no) REFERENCES equipment(equipment_no) ON DELETE CASCADE);"

    RunSQL "CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY NOT NULL,value TEXT,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"

    RunSQL "CREATE TABLE IF NOT EXISTS project (project_id INTEGER PRIMARY KEY AUTOINCREMENT,project_key TEXT NOT NULL UNIQUE,quotation_no TEXT,tla_report_no TEXT,tla_dos_no TEXT,sgs_report_no TEXT,company TEXT,contact_person TEXT,telephone TEXT,email TEXT,category TEXT,scope_type TEXT,site_premises TEXT,measurement_date TEXT,status TEXT NOT NULL DEFAULT 'PLANNED',year INTEGER,source_team TEXT,contract_amount REAL,project_amount REAL,area_m2 REAL,primary_points INTEGER,duplicate_points INTEGER,oa_points INTEGER,fb_points INTEGER,total_points INTEGER,remark TEXT,record_status TEXT NOT NULL DEFAULT 'ACTIVE',source_sheet TEXT,source_row INTEGER,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"

    RunSQL "CREATE TABLE IF NOT EXISTS raw_file (raw_file_id INTEGER PRIMARY KEY AUTOINCREMENT,file_name TEXT NOT NULL,original_path TEXT,stored_path TEXT,equipment_short_id TEXT,equipment_no TEXT,logging_date TEXT,parameter TEXT,format_family TEXT,project_id INTEGER,file_size INTEGER,file_sha256 TEXT,row_count INTEGER,import_status TEXT NOT NULL DEFAULT 'REGISTERED',parse_notes TEXT,notes TEXT,imported_by TEXT,imported_at TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(project_id) REFERENCES project(project_id),FOREIGN KEY(equipment_no) REFERENCES equipment(equipment_no),UNIQUE(file_name,logging_date,equipment_short_id));"

    RunSQL "CREATE INDEX IF NOT EXISTS idx_equipment_status ON equipment(record_status);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_equipment_serial ON equipment(serial_number);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_full_due ON equipment(next_full_calibration_date);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_point_due ON equipment(next_point_calibration_date);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_key ON project(project_key);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_company ON project(company);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_status ON project(status);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_year ON project(year);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_quotation ON project(quotation_no);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_project_record_status ON project(record_status);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_raw_file_short ON raw_file(equipment_short_id);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_raw_file_date ON raw_file(logging_date);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_raw_file_param ON raw_file(parameter);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_raw_file_status ON raw_file(import_status);"
    RunSQL "CREATE INDEX IF NOT EXISTS idx_raw_file_project ON raw_file(project_id);"

    RunSQL "CREATE VIEW IF NOT EXISTS vw_active_equipment AS SELECT * FROM equipment WHERE record_status='ACTIVE';"
    RunSQL "CREATE VIEW IF NOT EXISTS vw_suspended_equipment AS SELECT * FROM equipment WHERE record_status='SUSPENDED';"
    RunSQL "CREATE VIEW IF NOT EXISTS vw_active_project AS SELECT * FROM project WHERE record_status='ACTIVE';"
    RunSQL "CREATE VIEW IF NOT EXISTS vw_raw_file_active AS SELECT * FROM raw_file WHERE import_status <> 'DELETED';"

    RunSQL "INSERT OR IGNORE INTO schema_meta(key,value,updated_at) VALUES ('schema_name','IAQ',datetime('now'));"
    RunSQL "INSERT OR IGNORE INTO schema_meta(key,value,updated_at) VALUES ('schema_version','1',datetime('now'));"

End Sub

Private Sub EnsureEquipmentColumns(ByVal fields As Collection)

    Dim columns As Object
    Dim statement As LongPtr
    Dim rc As Long
    Dim field As Variant
    Dim kind As String
    Dim message As String

    On Error GoTo Failed

    Set columns = CreateObject("Scripting.Dictionary")
    columns.CompareMode = vbTextCompare

    statement = PrepareSQL("PRAGMA table_info(equipment);")
    rc = sqlite3_step(statement)

    Do While rc = SQLITE_ROW
        columns(ReadPointer(sqlite3_column_text16(statement, 1))) = True
        rc = sqlite3_step(statement)
    Loop

    If rc <> SQLITE_DONE Then Fail DBError()

    sqlite3_finalize statement
    statement = 0

    If Not columns.Exists("equipment_no") Then Fail "Existing equipment table has no equipment_no column. Use a new database or migrate the old schema."

    For Each field In fields
        If Not columns.Exists(CStr(field(0))) Then
            kind = CStr(field(2))
            If kind = "DATE" Then kind = "TEXT"
            RunSQL "ALTER TABLE equipment ADD COLUMN " & CStr(field(0)) & " " & kind & ";"
        End If
    Next field

    If Not columns.Exists("record_status") Then RunSQL "ALTER TABLE equipment ADD COLUMN record_status TEXT;"
    If Not columns.Exists("source_sheet") Then RunSQL "ALTER TABLE equipment ADD COLUMN source_sheet TEXT;"
    If Not columns.Exists("source_row") Then RunSQL "ALTER TABLE equipment ADD COLUMN source_row INTEGER;"
    If Not columns.Exists("created_at") Then RunSQL "ALTER TABLE equipment ADD COLUMN created_at TEXT;"
    If Not columns.Exists("updated_at") Then RunSQL "ALTER TABLE equipment ADD COLUMN updated_at TEXT;"

    Exit Sub

Failed:
    message = Err.Description
    On Error Resume Next
    If statement <> 0 Then sqlite3_finalize statement
    On Error GoTo 0
    Fail message

End Sub

'==========================================================
' Worksheet synchronization
'==========================================================

Private Sub SyncSheet(ByVal sourceBook As Workbook, ByVal sheetName As String, ByVal status As String, ByVal fields As Collection, ByVal seen As Object, ByRef processed As Long, ByRef skipped As Long)

    Dim ws As Worksheet
    Dim headers As Object
    Dim headerRow As Long
    Dim keyColumn As Long
    Dim lastRow As Long
    Dim lastColumn As Long
    Dim rowNumber As Long
    Dim key As String
    Dim rawKey As Variant

    Set ws = sourceBook.Worksheets(sheetName)

    mContext = sheetName & ": finding headers"

    headerRow = FindHeaderRow(ws)
    If headerRow = 0 Then Fail "Equipment No. header was not found in the first 30 rows of " & sheetName

    Set headers = HeaderMap(ws, headerRow)

    keyColumn = FindColumn(headers, "Equipment No.|Equipment Number")
    lastRow = ws.Cells(ws.Rows.Count, keyColumn).End(xlUp).Row
    lastColumn = ws.Cells(headerRow, ws.Columns.Count).End(xlToLeft).Column

    For rowNumber = headerRow + 1 To lastRow

        mContext = sheetName & ", row " & rowNumber

        rawKey = ws.Cells(rowNumber, keyColumn).Value2
        If IsError(rawKey) Then Fail "Equipment number contains an Excel error."

        key = Trim$(CStr(rawKey))

        If UCase$(key) Like "EM-EQ-*" Then

            key = UCase$(key)

            If seen.Exists(key) Then Fail "Duplicate equipment number: " & key & vbCrLf & "First occurrence: " & seen(key) & vbCrLf & "Second occurrence: " & mContext

            seen.Add key, mContext

            Application.StatusBar = "SQLite: " & mContext & " - " & key

            SaveEquipment ws, headers, rowNumber, key, status, fields
            SaveRequirements ws, headers, rowNumber, key
            SaveRawCells ws, headerRow, rowNumber, lastColumn, key

            processed = processed + 1

        ElseIf Len(key) > 0 Then

            skipped = skipped + 1

        End If

    Next rowNumber

End Sub

Private Sub SaveEquipment(ByVal ws As Worksheet, ByVal headers As Object, ByVal rowNumber As Long, ByVal key As String, ByVal status As String, ByVal fields As Collection)

    Dim field As Variant
    Dim columnNumber As Long
    Dim names As String
    Dim placeholders As String
    Dim updates As String
    Dim values() As Variant
    Dim count As Long
    Dim sql As String

    ReDim values(0 To fields.Count + 3)

    values(0) = key
    names = "equipment_no"
    placeholders = "?"
    count = 1

    For Each field In fields

        columnNumber = FindColumn(headers, CStr(field(1)))

        If columnNumber > 0 Then

            names = names & "," & CStr(field(0))
            placeholders = placeholders & ",?"
            updates = updates & CStr(field(0)) & "=excluded." & CStr(field(0)) & ","

            mContext = ws.Name & ", row " & rowNumber & ", equipment " & key & ", field " & CStr(field(0))

            values(count) = ConvertCell(ws.Cells(rowNumber, columnNumber), CStr(field(2)))
            count = count + 1

        End If

    Next field

    names = names & ",record_status,source_sheet,source_row"
    placeholders = placeholders & ",?,?,?"

    values(count) = status
    values(count + 1) = ws.Name
    values(count + 2) = rowNumber

    ReDim Preserve values(0 To count + 2)

    updates = updates & "record_status=excluded.record_status,"
    updates = updates & "source_sheet=excluded.source_sheet,"
    updates = updates & "source_row=excluded.source_row,"
    updates = updates & "updated_at=CURRENT_TIMESTAMP"

    sql = "INSERT INTO equipment(" & names & ") VALUES(" & placeholders & ") ON CONFLICT(equipment_no) DO UPDATE SET " & updates & ";"

    RunSQL sql, values

End Sub

Private Sub SaveRequirements(ByVal ws As Worksheet, ByVal headers As Object, ByVal rowNumber As Long, ByVal key As String)

    Dim sequence As Long
    Dim c1 As Long
    Dim c2 As Long
    Dim c3 As Long
    Dim v1 As Variant
    Dim v2 As Variant
    Dim v3 As Variant
    Dim sql As String

    For sequence = 1 To 3

        c1 = FindColumn(headers, "Calibration Requirement(" & sequence & ")")
        c2 = FindColumn(headers, "Calibration Interval(" & sequence & ")")
        c3 = FindColumn(headers, "Calibration By(" & sequence & ")")

        'Only synchronize a requirement when all three headers exist.
        'Missing headers must not erase an existing requirement.

        If c1 > 0 And c2 > 0 And c3 > 0 Then

            mContext = ws.Name & ", row " & rowNumber & ", requirement " & sequence

            v1 = ConvertCell(ws.Cells(rowNumber, c1), "TEXT")
            v2 = ConvertCell(ws.Cells(rowNumber, c2), "TEXT")
            v3 = ConvertCell(ws.Cells(rowNumber, c3), "TEXT")

            If IsNull(v1) And IsNull(v2) And IsNull(v3) Then

                RunSQL "DELETE FROM calibration_requirement WHERE equipment_no=? AND requirement_sequence=?;", Array(key, sequence)

            Else

                sql = "INSERT INTO calibration_requirement(equipment_no,requirement_sequence,calibration_requirement,calibration_interval,calibration_by) VALUES(?,?,?,?,?)"
                sql = sql & " ON CONFLICT(equipment_no,requirement_sequence) DO UPDATE SET calibration_requirement=excluded.calibration_requirement,calibration_interval=excluded.calibration_interval,calibration_by=excluded.calibration_by,updated_at=CURRENT_TIMESTAMP;"

                RunSQL sql, Array(key, sequence, v1, v2, v3)

            End If

        End If

    Next sequence

End Sub

Private Sub SaveRawCells(ByVal ws As Worksheet, ByVal headerRow As Long, ByVal rowNumber As Long, ByVal lastColumn As Long, ByVal key As String)

    Dim columnNumber As Long
    Dim value As Variant
    Dim header As String

    RunSQL "DELETE FROM equipment_excel_raw WHERE equipment_no=?;", Array(key)

    For columnNumber = 1 To lastColumn

        mContext = ws.Name & ", row " & rowNumber & ", raw column " & columnNumber

        value = ws.Cells(rowNumber, columnNumber).Value2
        If IsError(value) Then Fail "An Excel error was found. Correct the cell before importing."

        header = CStr(ws.Cells(headerRow, columnNumber).Value2)

        If IsEmpty(value) Then
            value = Null
        Else
            value = CStr(value)
        End If

        RunSQL "INSERT INTO equipment_excel_raw(equipment_no,source_sheet,column_number,header_text,value_text) VALUES(?,?,?,?,?);", Array(key, ws.Name, columnNumber, header, value)

    Next columnNumber

End Sub

'==========================================================
' Header handling
'==========================================================

Private Sub RequireSheet(ByVal sheetName As String)

    RequireSheetInWorkbook ThisWorkbook, sheetName

End Sub

Private Sub RequireSheetInWorkbook(ByVal sourceBook As Workbook, ByVal sheetName As String)

    Dim ws As Worksheet

    On Error Resume Next
    Set ws = sourceBook.Worksheets(sheetName)
    On Error GoTo 0

    If ws Is Nothing Then Fail "Required worksheet not found: " & sheetName & " in " & sourceBook.Name

End Sub

Public Function FindHeaderRow(ByVal ws As Worksheet) As Long

    Dim r As Long
    Dim c As Long
    Dim lastColumn As Long
    Dim key As String

    For r = 1 To 30

        lastColumn = ws.Cells(r, ws.Columns.Count).End(xlToLeft).Column

        For c = 1 To lastColumn

            key = NormalizeHeader(ws.Cells(r, c).Value2)

            If key = "equipmentno" Or key = "equipmentnumber" Then
                FindHeaderRow = r
                Exit Function
            End If

        Next c

    Next r

End Function

Public Function HeaderMap(ByVal ws As Worksheet, ByVal headerRow As Long) As Object

    Dim map As Object
    Dim c As Long
    Dim lastColumn As Long
    Dim key As String

    Set map = CreateObject("Scripting.Dictionary")
    map.CompareMode = vbTextCompare

    lastColumn = ws.Cells(headerRow, ws.Columns.Count).End(xlToLeft).Column

    For c = 1 To lastColumn

        key = NormalizeHeader(ws.Cells(headerRow, c).Value2)

        If Len(key) > 0 Then
            If map.Exists(key) Then Fail "Duplicate header in " & ws.Name & ": " & CStr(ws.Cells(headerRow, c).Value2)
            map.Add key, c
        End If

    Next c

    Set HeaderMap = map

End Function

Public Function FindColumn(ByVal headers As Object, ByVal aliases As String) As Long

    Dim aliasValue As Variant
    Dim key As String

    For Each aliasValue In Split(aliases, "|")

        key = NormalizeHeader(CStr(aliasValue))

        If headers.Exists(key) Then
            FindColumn = CLng(headers(key))
            Exit Function
        End If

    Next aliasValue

End Function

Public Function NormalizeHeader(ByVal value As Variant) As String

    Dim text As String
    Dim character As Variant

    If IsError(value) Or IsNull(value) Or IsEmpty(value) Then Exit Function

    text = LCase$(Trim$(CStr(value)))

    For Each character In Array(" ", vbTab, vbCr, vbLf, ChrW(160), ".", ",", "_", "/", "\", "(", ")", "-", "'", ":")
        text = Replace(text, CStr(character), "")
    Next character

    NormalizeHeader = text

End Function

'==========================================================
' Data conversion
'==========================================================

Public Function ConvertCell(ByVal cell As Range, ByVal kind As String) As Variant

    Dim value As Variant
    Dim text As String
    Dim numberValue As Double

    value = cell.Value2

    If IsError(value) Then Fail "Excel error in cell " & cell.Address(False, False)

    If IsEmpty(value) Then
        ConvertCell = Null
        Exit Function
    End If

    text = Trim$(CStr(value))

    If Len(text) = 0 Then
        ConvertCell = Null
        Exit Function
    End If

    'Keep literal text such as N/A or "-" in text fields.
    If kind = "TEXT" Then
        ConvertCell = CStr(value)
        Exit Function
    End If

    If text = "-" Or text = "\" Or UCase$(text) = "N/A" Or UCase$(text) = "NA" Or InStr(1, text, "Non Calibration", vbTextCompare) > 0 Then
        ConvertCell = Null
        Exit Function
    End If

    If kind = "DATE" Then
        ConvertCell = DateCellValue(cell)
        Exit Function
    End If

    If kind = "REAL" Then
        text = Replace(text, "HKD", "", 1, -1, vbTextCompare)
        text = Replace(text, "HK$", "", 1, -1, vbTextCompare)
        text = Replace(text, "$", "")
        text = Replace(text, ",", "")
        text = Replace(text, " ", "")
    End If

    If Not IsNumeric(text) Then Fail "Invalid numeric value in " & cell.Address(False, False) & ": " & CStr(value)

    numberValue = CDbl(text)

    If kind = "INTEGER" Then
        If numberValue <> Fix(numberValue) Then Fail "Expected a whole number in " & cell.Address(False, False)
    End If

    ConvertCell = numberValue

End Function

Public Function DateCellValue(ByVal cell As Range) As String

    Dim value As Variant
    Dim text As String
    Dim parts As Variant
    Dim y As Long
    Dim m As Long
    Dim d As Long
    Dim result As Date
    Dim serial As Double

    value = cell.Value2

    If IsNumeric(value) Then

        serial = CDbl(value)

        If serial < 1 Or serial > 2950000 Then Fail "Invalid Excel date serial in " & cell.Address(False, False)

        If ThisWorkbook.Date1904 Then
            result = DateSerial(1904, 1, 1) + Fix(serial)
        Else
            result = DateSerial(1899, 12, 30) + Fix(serial)
        End If

    Else

        text = Trim$(CStr(value))
        text = Replace(text, ".", "/")
        text = Replace(text, "-", "/")
        parts = Split(text, "/")

        If UBound(parts) <> 2 Then Fail "Invalid text date in " & cell.Address(False, False) & ". Use a real Excel date, YYYY-MM-DD or DD/MM/YYYY."

        If Not IsNumeric(parts(0)) Or Not IsNumeric(parts(1)) Or Not IsNumeric(parts(2)) Then Fail "Invalid text date in " & cell.Address(False, False) & ". Use a real Excel date or a numeric date format."

        If Len(parts(0)) = 4 Then
            y = CLng(parts(0))
            m = CLng(parts(1))
            d = CLng(parts(2))
        ElseIf Len(parts(2)) = 4 Then
            d = CLng(parts(0))
            m = CLng(parts(1))
            y = CLng(parts(2))
        Else
            Fail "Use a four-digit year in " & cell.Address(False, False)
        End If

        If y < 1900 Or y > 9999 Or m < 1 Or m > 12 Or d < 1 Or d > 31 Then Fail "Invalid date in " & cell.Address(False, False)

        result = DateSerial(y, m, d)

        If Year(result) <> y Or Month(result) <> m Or Day(result) <> d Then Fail "Invalid calendar date in " & cell.Address(False, False)

    End If

    DateCellValue = Format$(result, "yyyy-mm-dd")

End Function

'==========================================================
' Generic query helper (shared with the UI layer)
'
' Returns a Collection:
'   Item 1    = header names (Variant array)
'   Items 2.. = row values   (Variant arrays, Null for SQL NULL)
'==========================================================

Public Function QueryRows(ByVal sql As String, Optional ByVal values As Variant) As Collection

    Dim statement As LongPtr
    Dim rc As Long
    Dim columnCount As Long
    Dim c As Long
    Dim i As Long
    Dim parameterIndex As Long
    Dim header() As Variant
    Dim rowValues() As Variant
    Dim rows As New Collection
    Dim message As String

    On Error GoTo Failed

    statement = PrepareSQL(sql)

    If Not IsMissing(values) Then
        parameterIndex = 1
        For i = LBound(values) To UBound(values)
            BindValue statement, parameterIndex, values(i)
            parameterIndex = parameterIndex + 1
        Next i
    End If

    columnCount = sqlite3_column_count(statement)

    ReDim header(0 To columnCount - 1)
    For c = 0 To columnCount - 1
        header(c) = ReadPointer(sqlite3_column_name16(statement, c))
    Next c
    rows.Add header

    rc = sqlite3_step(statement)

    Do While rc = SQLITE_ROW

        ReDim rowValues(0 To columnCount - 1)

        For c = 0 To columnCount - 1
            If sqlite3_column_type(statement, c) = 5 Then
                rowValues(c) = Null
            Else
                rowValues(c) = ReadPointer(sqlite3_column_text16(statement, c))
            End If
        Next c

        rows.Add rowValues
        rc = sqlite3_step(statement)

    Loop

    If rc <> SQLITE_DONE Then Fail DBError()

    sqlite3_finalize statement
    statement = 0

    Set QueryRows = rows
    Exit Function

Failed:
    message = Err.Description

    On Error Resume Next
    If statement <> 0 Then sqlite3_finalize statement
    On Error GoTo 0

    Fail message

End Function
