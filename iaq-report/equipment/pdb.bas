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
