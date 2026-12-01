Attribute VB_Name = "modImportSiteForm"
Option Explicit

' ============================================================
' Import EM-WS-001 site form data into this workbook
'   Source : EM-WS-001*.xls* , sheet "Site-Form (A)" or "Site-Form (B)" , X6:AK34
'   Target : this workbook , sheet "Input" , B3:O31  (values only, overwrite)
'
' Macros:
'   ImportSiteForm     - ask which sheet (Yes = A, No = B, Cancel = quit)
'   ImportSiteForm_A   - import Site-Form (A) directly
'   ImportSiteForm_B   - import Site-Form (B) directly
' ============================================================

Private Const SRC_ADDR As String = "X6:AK34"
Private Const DST_SHEET As String = "Input"
Private Const DST_ADDR As String = "B3:O31"
Private Const FILE_PREFIX As String = "EM-WS-001"

Private mLastFolder As String

Public Sub ImportSiteForm()
    Dim ans As VbMsgBoxResult
    ans = MsgBox("Import which site form?" & vbCrLf & vbCrLf & _
                 "Yes    =  Site-Form (A)" & vbCrLf & _
                 "No     =  Site-Form (B)" & vbCrLf & _
                 "Cancel =  Quit", _
                 vbYesNoCancel + vbQuestion, "Import EM-WS-001")
    Select Case ans
        Case vbYes: DoImport "Site-Form (A)"
        Case vbNo: DoImport "Site-Form (B)"
    End Select
End Sub

Public Sub ImportSiteForm_A()
    DoImport "Site-Form (A)"
End Sub

Public Sub ImportSiteForm_B()
    DoImport "Site-Form (B)"
End Sub

' filePath is optional: when empty a file dialog is shown.
' Returns True when data was copied.
Public Function DoImport(ByVal sheetName As String, Optional ByVal filePath As String = "") As Boolean
    Dim wbSrc As Workbook
    Dim wsSrc As Worksheet
    Dim wsDst As Worksheet
    Dim openedHere As Boolean
    Dim oldSec As Long
    Dim oldScreen As Boolean, oldEvents As Boolean, oldAlerts As Boolean
    Dim errMsg As String
    Dim wb As Workbook

    If Len(filePath) = 0 Then filePath = PickFile()
    If Len(filePath) = 0 Then Exit Function          ' user cancelled

    On Error Resume Next
    Set wsDst = ThisWorkbook.Worksheets(DST_SHEET)
    On Error GoTo 0
    If wsDst Is Nothing Then
        MsgBox "Sheet """ & DST_SHEET & """ not found in this workbook.", vbCritical, "Import EM-WS-001"
        Exit Function
    End If

    oldScreen = Application.ScreenUpdating
    oldEvents = Application.EnableEvents
    oldAlerts = Application.DisplayAlerts
    oldSec = Application.AutomationSecurity

    On Error GoTo EH
    Application.ScreenUpdating = False
    Application.EnableEvents = False
    Application.DisplayAlerts = False
    Application.AutomationSecurity = 3               ' msoAutomationSecurityForceDisable: do not run source macros

    ' Already open?
    For Each wb In Application.Workbooks
        If StrComp(wb.FullName, filePath, vbTextCompare) = 0 Then
            Set wbSrc = wb
            Exit For
        End If
    Next wb

    If Not wbSrc Is Nothing Then
        If wbSrc Is ThisWorkbook Then Err.Raise vbObjectError + 1, , "The selected file is this workbook."
    Else
        Set wbSrc = Workbooks.Open(Filename:=filePath, UpdateLinks:=0, ReadOnly:=True, AddToMru:=False)
        openedHere = True
    End If

    On Error Resume Next
    Set wsSrc = wbSrc.Worksheets(sheetName)
    On Error GoTo EH
    If wsSrc Is Nothing Then Err.Raise vbObjectError + 2, , "Sheet """ & sheetName & """ not found in " & wbSrc.Name

    ' values only, overwrite
    wsDst.Range(DST_ADDR).Value2 = wsSrc.Range(SRC_ADDR).Value2
    DoImport = True

Cleanup:
    On Error Resume Next
    If openedHere Then wbSrc.Close SaveChanges:=False
    Application.AutomationSecurity = oldSec
    Application.DisplayAlerts = oldAlerts
    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    On Error GoTo 0

    If DoImport Then
        MsgBox "Imported " & sheetName & " (" & SRC_ADDR & ")" & vbCrLf & _
               "from: " & filePath & vbCrLf & _
               "to: " & DST_SHEET & "!" & DST_ADDR, vbInformation, "Import EM-WS-001"
    ElseIf Len(errMsg) > 0 Then
        MsgBox "Import failed:" & vbCrLf & errMsg, vbCritical, "Import EM-WS-001"
    End If
    Exit Function

EH:
    errMsg = Err.Description
    Resume Cleanup
End Function

Private Function PickFile() As String
    Dim startDir As String
    Dim oldDir As String
    Dim v As Variant

    oldDir = CurDir$
    startDir = mLastFolder
    If Len(startDir) = 0 Then startDir = ThisWorkbook.Path

    ' GetOpenFilename opens in the current folder, so switch to the start folder first
    If Len(startDir) > 0 Then
        On Error Resume Next
        ChDrive startDir
        ChDir startDir
        On Error GoTo 0
    End If

    v = Application.GetOpenFilename( _
            FileFilter:=FILE_PREFIX & " files (" & FILE_PREFIX & "*.xls*)," & FILE_PREFIX & "*.xls*," & _
                        "All Excel files (*.xls*),*.xls*", _
            FilterIndex:=1, _
            Title:="Select " & FILE_PREFIX & " site form", _
            MultiSelect:=False)

    On Error Resume Next
    ChDrive oldDir
    ChDir oldDir
    On Error GoTo 0

    If VarType(v) = vbBoolean Then Exit Function     ' False = cancelled
    PickFile = CStr(v)
    mLastFolder = Left$(PickFile, InStrRev(PickFile, "\"))
End Function
