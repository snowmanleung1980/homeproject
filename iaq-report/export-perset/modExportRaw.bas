Attribute VB_Name = "modExportRaw"
Option Explicit

' ============================================================
' Export instrument RAW files from the per-set workbook
'   Source : this workbook, sheet "RAW"
'            Row 16 holds EM-EQ-{category}-{unit} for each column
'            (C=PM10, D=CO2, H=VOC, I=O3, J=HCHO, K=Rn, AA..AD=NO2)
'            Date in A, time in B, data from row 19 down
'   Output : one file per instrument per date, same layout as
'            the RAW folder samples:
'              (PM10) 018-1\018-1-20260416.csv
'              (CO2) 019-1\019-1-20260416.xls   (LogDat2 text)
'              (TVOC) 010-2\010-2-20260416.txt
'              (O3) 013-1\013-1-20260416.csv
'              (HCHO) 020-1\020-1-20260416.csv
'              (NO2) 014-5\014-5-20260416.csv
'              (Rn) 011-1\011-1-20260416.tsv
'
' Time: after import, column B is usually rounded onto a shared
'   interval grid (often 5 minutes). Each instrument/date gets a
'   random minute offset within plus/minus half the interval
'   (for 5 min: -2 to +2), so start times look natural again.
'   Instruments whose original files have seconds (7545, AM520,
'   ppbRAE, HCHO) also get a random start second. Aeroqual and
'   Radon have no seconds; only the minute is shifted.
'   Extra fields that cannot be rebuilt from perSet are left
'   blank or given a simple placeholder, like Aeroqual's IDs.
'
' Macros:
'   ExportInstrumentRaw  - pick a folder and write the files
' ============================================================

Private Const SHEET_NAME As String = "RAW"
Private Const ID_ROW As Long = 16
Private Const FIRST_ROW As Long = 19
Private Const DATE_COL As String = "A"
Private Const TIME_COL As String = "B"
Private Const DEFAULT_INTERVAL As Double = 5# / 1440#   ' 5 minutes

Public Sub ExportInstrumentRaw()
    ExportInstrumentRawTo ""
End Sub

' folderPath is optional: when empty a folder dialog is shown.
Public Sub ExportInstrumentRawTo(Optional ByVal folderPath As String = "")
    Dim ws As Worksheet
    Dim lastRow As Long, lastCol As Long
    Dim jobs As Collection
    Dim job As Variant
    Dim existing As Collection
    Dim ans As VbMsgBoxResult
    Dim nFiles As Long, nSkip As Long
    Dim msg As String, errMsg As String
    Dim oldScreen As Boolean, oldEvents As Boolean, oldCalc As XlCalculation
    Dim quiet As Boolean

    quiet = (Len(folderPath) > 0)

    On Error Resume Next
    Set ws = ThisWorkbook.Worksheets(SHEET_NAME)
    On Error GoTo 0
    If ws Is Nothing Then
        MsgBox "Sheet """ & SHEET_NAME & """ not found.", vbCritical, "Export instrument RAW"
        Exit Sub
    End If

    lastRow = ws.Cells(ws.Rows.Count, TIME_COL).End(xlUp).Row
    If lastRow < FIRST_ROW Then
        MsgBox "No time data found in column B from row " & FIRST_ROW & ".", vbExclamation, "Export instrument RAW"
        Exit Sub
    End If

    lastCol = ws.Cells(ID_ROW, ws.Columns.Count).End(xlToLeft).Column
    If lastCol < 3 Then
        MsgBox "No instrument IDs found in row " & ID_ROW & ".", vbExclamation, "Export instrument RAW"
        Exit Sub
    End If

    Randomize
    Set jobs = BuildJobs(ws, lastRow, lastCol)
    If jobs.Count = 0 Then
        MsgBox "Row " & ID_ROW & " has no EM-EQ- IDs with data to export.", vbExclamation, "Export instrument RAW"
        Exit Sub
    End If

    If Len(folderPath) = 0 Then folderPath = PickFolder()
    If Len(folderPath) = 0 Then Exit Sub
    If Right$(folderPath, 1) <> "\" Then folderPath = folderPath & "\"

    Set existing = ExistingTargets(jobs, folderPath)
    If existing.Count > 0 And Not quiet Then
        ans = MsgBox(existing.Count & " output file(s) already exist. Overwrite them?" & vbCrLf & vbCrLf & _
                     "Folder: " & folderPath, vbYesNoCancel + vbQuestion, "Export instrument RAW")
        If ans <> vbYes Then Exit Sub
    End If

    oldScreen = Application.ScreenUpdating
    oldEvents = Application.EnableEvents
    oldCalc = Application.Calculation
    On Error GoTo EH
    Application.ScreenUpdating = False
    Application.EnableEvents = False
    Application.Calculation = xlCalculationManual

    For Each job In jobs
        If WriteJob(ws, job, folderPath) Then
            nFiles = nFiles + 1
        Else
            nSkip = nSkip + 1
        End If
    Next job

Cleanup:
    On Error Resume Next
    Application.Calculation = oldCalc
    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    On Error GoTo 0

    If Len(errMsg) > 0 Then
        MsgBox "Export failed:" & vbCrLf & errMsg, vbCritical, "Export instrument RAW"
        Exit Sub
    End If

    msg = "Exported " & nFiles & " file(s) to:" & vbCrLf & folderPath
    If nSkip > 0 Then msg = msg & vbCrLf & nSkip & " instrument/date group(s) were skipped."
    If quiet Then
        Debug.Print msg
    Else
        MsgBox msg, vbInformation, "Export instrument RAW"
    End If
    Exit Sub

EH:
    errMsg = Err.Description
    Resume Cleanup
End Sub

' job array:
'   0 shortId (018-1)
'   1 category (18)
'   2 param tag (PM10)
'   3 source column letter (C)
'   4 date serial (Integer part)
'   5 start seconds (0-59) used for this instrument on this run
'   6 minute offset (e.g. -2 to +2) for this instrument/date
'   7 interval in days
Private Function BuildJobs(ByVal ws As Worksheet, ByVal lastRow As Long, ByVal lastCol As Long) As Collection
    Dim jobs As New Collection
    Dim c As Long, r As Long
    Dim eq As String, shortId As String, param As String
    Dim cat As Long, unit As Long
    Dim interval As Double
    Dim secMap As Object
    Dim key As String, d As Date
    Dim hasVal As Boolean

    interval = DetectInterval(ws, lastRow)
    Set secMap = CreateObject("Scripting.Dictionary")
    secMap.CompareMode = vbTextCompare

    For c = 3 To lastCol   ' C onwards
        eq = LabelOf(ws.Cells(ID_ROW, c).Value2)
        If ParseEqId(eq, cat, unit, shortId) Then
            param = ParamOf(cat)
            If Len(param) = 0 Then GoTo NextCol
            If Not secMap.Exists(shortId) Then
                If CatHasSeconds(cat) Then
                    If cat = 20 Then
                        secMap(shortId) = 20 + Int(Rnd * 31)   ' 20-50 for HCHO first point
                    Else
                        secMap(shortId) = 5 + Int(Rnd * 51)    ' 5-55, never 0
                    End If
                Else
                    secMap(shortId) = 0
                End If
            End If
            For r = FIRST_ROW To lastRow
                If IsNumberCell(ws.Cells(r, TIME_COL).Value2) Then
                    hasVal = IsNumberCell(ws.Cells(r, c).Value2)
                    If hasVal Then
                        d = DateOfRow(ws, r)
                        If d > 0 Then
                            key = shortId & "|" & Format$(d, "yyyymmdd")
                            If Not JobExists(jobs, key) Then
                                jobs.Add Array(shortId, cat, param, ColLetter(c), CDbl(d), _
                                               CLng(secMap(shortId)), MinuteOffset(interval), interval, key), key
                            End If
                        End If
                    End If
                End If
            Next r
        End If
NextCol:
    Next c
    Set BuildJobs = jobs
End Function

Private Function JobExists(ByVal jobs As Collection, ByVal key As String) As Boolean
    On Error Resume Next
    Dim dummy As Variant
    dummy = jobs(key)
    JobExists = (Err.Number = 0)
    Err.Clear
End Function

Private Function ExistingTargets(ByVal jobs As Collection, ByVal folderPath As String) As Collection
    Dim found As New Collection
    Dim job As Variant
    Dim p As String
    Dim fso As Object
    Set fso = CreateObject("Scripting.FileSystemObject")
    For Each job In jobs
        p = TargetPath(folderPath, job)
        If fso.FileExists(p) Then found.Add p
    Next job
    Set ExistingTargets = found
End Function

Private Function WriteJob(ByVal ws As Worksheet, ByVal job As Variant, ByVal folderPath As String) As Boolean
    Dim shortId As String, param As String, col As String
    Dim cat As Long, sec As Long, minOff As Long
    Dim daySerial As Double, interval As Double
    Dim times() As Date, vals() As Double, ok() As Boolean
    Dim tH() As Double, hH() As Double, co() As Double
    Dim hasTH() As Boolean, hasH() As Boolean, hasCO() As Boolean
    Dim n As Long
    Dim path As String, text As String

    shortId = CStr(job(0))
    cat = CLng(job(1))
    param = CStr(job(2))
    col = CStr(job(3))
    daySerial = CDbl(job(4))
    sec = CLng(job(5))
    minOff = CLng(job(6))
    interval = CDbl(job(7))

    n = CollectDay(ws, col, daySerial, interval, sec, minOff, cat, times, vals, ok, tH, hH, co, hasTH, hasH, hasCO)
    If n = 0 Then Exit Function

    path = TargetPath(folderPath, job)
    EnsureFolder Left$(path, InStrRev(path, "\"))

    Select Case cat
        Case 19: text = BuildLogDat2(times, vals, tH, hH, co, hasTH, hasH, hasCO, n, interval)
        Case 18: text = BuildAM520(times, vals, n, interval)
        Case 10: text = BuildPPBRAE(times, vals, n, interval)
        Case 20: text = BuildHCHO(times, vals, tH, hH, hasTH, hasH, n, sec)
        Case 13: text = BuildAeroqual(times, vals, n, "O3", 3)
        Case 14: text = BuildAeroqual(times, vals, n, "NO2", 3)
        Case 15: text = BuildAeroqual(times, vals, n, "H2S", 2)
        Case 11: text = BuildRadon(times, vals, hH, hasH, n, interval)
        Case Else: Exit Function
    End Select

    Select Case cat
        Case 10
            WriteTextFile path, text, "utf-16"
        Case 13, 14, 15
            WriteTextFile path, text, "big5"
        Case 18
            WriteUtf8NoBom path, text
        Case Else
            WriteTextFile path, text, "windows-1252"
    End Select
    WriteJob = True
End Function

Private Function CollectDay(ByVal ws As Worksheet, ByVal col As String, ByVal daySerial As Double, _
                            ByVal interval As Double, ByVal sec As Long, ByVal minOff As Long, ByVal cat As Long, _
                            ByRef times() As Date, ByRef vals() As Double, ByRef ok() As Boolean, _
                            ByRef tH() As Double, ByRef hH() As Double, ByRef co() As Double, _
                            ByRef hasTH() As Boolean, ByRef hasH() As Boolean, ByRef hasCO() As Boolean) As Long
    Dim lastRow As Long, r As Long, n As Long, i As Long
    Dim d As Date, baseTime As Date, firstRounded As Date
    Dim haveFirst As Boolean
    Dim extraTH As Boolean, extraCO As Boolean

    lastRow = ws.Cells(ws.Rows.Count, TIME_COL).End(xlUp).Row
    extraTH = (cat = 19 Or cat = 20 Or cat = 11)
    extraCO = (cat = 19)

    ' count
    For r = FIRST_ROW To lastRow
        If IsNumberCell(ws.Cells(r, TIME_COL).Value2) Then
            If DateOfRow(ws, r) = CDate(daySerial) Then
                If IsNumberCell(ws.Cells(r, col).Value2) Then n = n + 1
            End If
        End If
    Next r
    If n = 0 Then Exit Function

    ReDim times(1 To n)
    ReDim vals(1 To n)
    ReDim ok(1 To n)
    ReDim tH(1 To n)
    ReDim hH(1 To n)
    ReDim co(1 To n)
    ReDim hasTH(1 To n)
    ReDim hasH(1 To n)
    ReDim hasCO(1 To n)

    i = 0
    For r = FIRST_ROW To lastRow
        If IsNumberCell(ws.Cells(r, TIME_COL).Value2) Then
            d = DateOfRow(ws, r)
            If d = CDate(daySerial) Then
                If IsNumberCell(ws.Cells(r, col).Value2) Then
                    i = i + 1
                    vals(i) = CDbl(ws.Cells(r, col).Value2)
                    ok(i) = True
                    baseTime = TimeOfRow(ws, r)
                    ' Snap the imported (usually rounded) time to the minute, then add
                    ' this instrument's random minute offset and start second.
                    ' Using the row's own time keeps lunch gaps in the right place.
                    firstRounded = DateSerial(Year(d), Month(d), Day(d)) + (baseTime - Int(CDbl(baseTime)))
                    firstRounded = Int(firstRounded * 1440# + 0.5) / 1440#
                    times(i) = firstRounded + (minOff / 1440#) + (sec / 86400#)
                    If extraTH Then
                        If IsNumberCell(ws.Cells(r, "E").Value2) Then
                            tH(i) = CDbl(ws.Cells(r, "E").Value2)
                            hasTH(i) = True
                        End If
                        If IsNumberCell(ws.Cells(r, "F").Value2) Then
                            hH(i) = CDbl(ws.Cells(r, "F").Value2)
                            hasH(i) = True
                        End If
                    End If
                    If extraCO Then
                        If IsNumberCell(ws.Cells(r, "G").Value2) Then
                            co(i) = CDbl(ws.Cells(r, "G").Value2)
                            hasCO(i) = True
                        End If
                    End If
                End If
            End If
        End If
    Next r
    CollectDay = n
End Function

' ------------------------------------------------------------
' File builders
' ------------------------------------------------------------

Private Function BuildLogDat2(ByRef times() As Date, ByRef co2() As Double, ByRef tH() As Double, _
                              ByRef hH() As Double, ByRef co() As Double, ByRef hasTH() As Boolean, _
                              ByRef hasH() As Boolean, ByRef hasCO() As Boolean, ByVal n As Long, _
                              ByVal interval As Double) As String
    Dim b As String, i As Long
    Dim startT As Date, lastT As Date, dur As Double
    Dim pts As Long
    Dim sCO2 As String, sT As String, sH As String, sCO As String
    Dim avgCO2 As Double, minCO2 As Double, maxCO2 As Double
    Dim avgT As Double, minT As Double, maxT As Double, nT As Long
    Dim avgH As Double, minH As Double, maxH As Double, nH As Long
    Dim avgCO As Double, minCO As Double, maxCO As Double, nCO As Long
    Dim iMinCO2 As Long, iMaxCO2 As Long, iMinT As Long, iMaxT As Long
    Dim iMinH As Long, iMaxH As Long, iMinCO As Long, iMaxCO As Long

    startT = times(1) - interval
    lastT = times(n)
    dur = lastT - startT
    pts = n

    StatsD co2, n, True, avgCO2, minCO2, maxCO2, iMinCO2, iMaxCO2
    StatsD tH, n, hasTH, avgT, minT, maxT, iMinT, iMaxT
    StatsD hH, n, hasH, avgH, minH, maxH, iMinH, iMaxH
    StatsD co, n, hasCO, avgCO, minCO, maxCO, iMinCO, iMaxCO
    For i = 1 To n
        If hasTH(i) Then nT = nT + 1
        If hasH(i) Then nH = nH + 1
        If hasCO(i) Then nCO = nCO + 1
    Next i

    b = "LogDat2 Data File" & vbCrLf & vbCrLf
    b = b & "Model Number:" & vbTab & "7545" & vbCrLf
    b = b & "Serial Number:" & vbTab & vbCrLf
    b = b & "Test ID:" & vbTab & "001" & vbCrLf
    b = b & "Test Abbreviation:" & vbTab & "Test 001" & vbCrLf
    b = b & "Start Date:" & vbTab & Format$(startT, "dd/mm/yyyy") & vbCrLf
    b = b & "Start Time:" & vbTab & Format$(startT, "hh:mm:ss") & vbCrLf
    b = b & "Duration (dd:hh:mm:ss):" & vbTab & FormatDuration(dur) & vbCrLf
    b = b & "Log Interval (mm:ss):" & vbTab & FormatInterval(interval) & vbCrLf
    b = b & "Number of points:" & vbTab & CStr(pts) & vbCrLf
    b = b & "Notes:" & vbTab & "Test 001" & vbCrLf & vbCrLf
    b = b & "Statistics" & vbTab & "Channel:" & vbTab & "CO2" & vbTab & "T" & vbTab & "H" & vbTab & "CO" & vbCrLf
    b = b & vbTab & "Units:" & vbTab & "ppm" & vbTab & "deg C" & vbTab & "%rh" & vbTab & "ppm" & vbCrLf
    b = b & vbTab & "Average:" & vbTab & CStr(CLng(Round(avgCO2, 0))) & vbTab & FormatNum(avgT, 1) & vbTab & FormatNum(avgH, 1) & vbTab & FormatNum(avgCO, 1) & vbCrLf
    b = b & vbTab & "Minimum:" & vbTab & CStr(CLng(Round(minCO2, 0))) & vbTab & FormatNum(minT, 1) & vbTab & FormatNum(minH, 1) & vbTab & FormatNum(minCO, 1) & vbCrLf
    b = b & vbTab & "Time of Minimum:" & vbTab & Format$(times(iMinCO2), "hh:mm:ss") & vbTab & ZTime(hasTH, nT, iMinT, times) & vbTab & ZTime(hasH, nH, iMinH, times) & vbTab & ZTime(hasCO, nCO, iMinCO, times) & vbCrLf
    b = b & vbTab & "Date of Minimum:" & vbTab & Format$(times(iMinCO2), "dd/mm/yyyy") & vbTab & ZDate(hasTH, nT, iMinT, times) & vbTab & ZDate(hasH, nH, iMinH, times) & vbTab & ZDate(hasCO, nCO, iMinCO, times) & vbCrLf
    b = b & vbTab & "Maximum:" & vbTab & CStr(CLng(Round(maxCO2, 0))) & vbTab & FormatNum(maxT, 1) & vbTab & FormatNum(maxH, 1) & vbTab & FormatNum(maxCO, 1) & vbCrLf
    b = b & vbTab & "Time of Maximum:" & vbTab & Format$(times(iMaxCO2), "hh:mm:ss") & vbTab & ZTime(hasTH, nT, iMaxT, times) & vbTab & ZTime(hasH, nH, iMaxH, times) & vbTab & ZTime(hasCO, nCO, iMaxCO, times) & vbCrLf
    b = b & vbTab & "Date of Maximum:" & vbTab & Format$(times(iMaxCO2), "dd/mm/yyyy") & vbTab & ZDate(hasTH, nT, iMaxT, times) & vbTab & ZDate(hasH, nH, iMaxH, times) & vbTab & ZDate(hasCO, nCO, iMaxCO, times) & vbCrLf
    b = b & vbCrLf
    b = b & "Calibration" & vbTab & "Meter:" & vbTab & vbCrLf
    b = b & "Calibration" & vbTab & "Sensor:" & vbCrLf
    b = b & vbTab & "Cal. Date" & vbCrLf & vbCrLf
    b = b & "Date" & vbTab & "Time" & vbTab & "CO2" & vbTab & "T" & vbTab & "H" & vbTab & "CO" & vbCrLf
    b = b & "dd/MM/yyyy" & vbTab & "hh:mm:ss" & vbTab & "ppm" & vbTab & "deg C" & vbTab & "%rh" & vbTab & "ppm" & vbCrLf
    For i = 1 To n
        sCO2 = CStr(CLng(Round(co2(i), 0)))
        If hasTH(i) Then sT = FormatNum(tH(i), 1) Else sT = ""
        If hasH(i) Then sH = FormatNum(hH(i), 1) Else sH = ""
        If hasCO(i) Then sCO = FormatNum(co(i), 1) Else sCO = "Invalid"
        b = b & Format$(times(i), "dd/mm/yyyy") & vbTab & Format$(times(i), "hh:mm:ss") & vbTab & _
            sCO2 & vbTab & sT & vbTab & sH & vbTab & sCO & vbCrLf
    Next i
    BuildLogDat2 = b
End Function

Private Function BuildAM520(ByRef times() As Date, ByRef vals() As Double, ByVal n As Long, ByVal interval As Double) As String
    Dim b As String, i As Long
    Dim startT As Date, lastT As Date, dur As Double
    Dim avg As Double, mn As Double, mx As Double
    Dim iMin As Long, iMax As Long
    Dim unit As String

    startT = times(1) - interval
    lastT = times(n)
    dur = lastT - startT
    StatsD vals, n, True, avg, mn, mx, iMin, iMax
    unit = "mg/m" & ChrW$(&HB3)   ' written as UTF-8 U+00B3

    b = "TrakPro Version 5.0.0.24 ASCII Data File" & vbCrLf & vbCrLf
    b = b & "Instrument Name:,SidePak Aerosol Monitor" & vbCrLf
    b = b & "Model Number:,AM520" & vbCrLf
    b = b & "Serial Number:," & vbCrLf
    b = b & "Test Name:,Test 2" & vbCrLf
    b = b & "Start Date:," & Format$(startT, "mm/dd/yyyy") & vbCrLf
    b = b & "Start Time:," & Format$(startT, "hh:mm:ss") & vbCrLf
    b = b & "Duration (dd:hh:mm:ss):," & FormatDurationAM(dur) & vbCrLf
    b = b & "Log Interval (mm:ss):," & FormatInterval(interval) & vbCrLf
    b = b & "Number of points:," & CStr(n) & vbCrLf
    b = b & "Description:," & vbCrLf & vbCrLf
    b = b & "Statistics Channel: ,Aerosol" & vbCrLf
    b = b & ",Units:," & unit & vbCrLf
    b = b & ",Average:," & TrimNum(avg, 3) & vbCrLf
    b = b & ",Minimum:," & TrimNum(mn, 3) & vbCrLf
    b = b & ",Time of Minimum:," & Format$(times(iMin), "hh:mm:ss") & vbCrLf
    b = b & ",Date of Minimum:," & Format$(times(iMin), "mm/dd/yyyy") & vbCrLf
    b = b & ",Maximum:," & TrimNum(mx, 3) & vbCrLf
    b = b & ",Time of Maximum:," & Format$(times(iMax), "hh:mm:ss") & vbCrLf
    b = b & ",Date of Maximum:," & Format$(times(iMax), "mm/dd/yyyy") & vbCrLf & vbCrLf
    b = b & ",TWA:," & TrimNum(avg, 3) & vbCrLf & vbCrLf
    b = b & "Calibration Sensor: ,Aerosol" & vbCrLf
    b = b & ",Cal factor:,1" & vbCrLf
    b = b & ",Cal date:," & vbCrLf
    b = b & ",Cal name:," & vbCrLf & vbCrLf
    b = b & "Date,Time,Concentration" & vbCrLf
    b = b & "MM/dd/yyyy,HH:mm:ss," & unit & vbCrLf
    For i = 1 To n
        b = b & Format$(times(i), "mm/dd/yyyy") & "," & Format$(times(i), "hh:mm:ss") & "," & TrimNum(vals(i), 3) & vbCrLf
    Next i
    b = b & vbCrLf
    BuildAM520 = b
End Function

Private Function BuildPPBRAE(ByRef times() As Date, ByRef vals() As Double, ByVal n As Long, ByVal interval As Double) As String
    Dim b As String, i As Long
    Dim beginT As Date, endT As Date
    Dim avg As Double, mn As Double, mx As Double
    Dim iMin As Long, iMax As Long
    Dim period As Long
    Dim line2 As String

    beginT = times(1) - interval
    endT = times(n)
    period = CLng(Round(interval * 86400#, 0))
    If period <= 0 Then period = 300
    StatsD vals, n, True, avg, mn, mx, iMin, iMax
    line2 = Format$(beginT, "yy/mm/dd hh:mm")

    b = String$(60, "=") & vbCrLf
    b = b & line2 & vbCrLf
    b = b & String$(60, "*") & vbCrLf
    b = b & "Summary" & vbCrLf
    b = b & String$(60, "-") & vbCrLf
    b = b & "Unit Name" & vbTab & "ppbRAE 3000 +(PGM-7340)" & vbCrLf
    b = b & "Unit SN" & vbTab & vbCrLf
    b = b & "Unit Firmware Ver" & vbTab & vbCrLf
    b = b & String$(60, "-") & vbCrLf
    b = b & "Running Mode" & vbTab & "Hygiene Mode" & vbCrLf
    b = b & "Datalog Mode" & vbTab & "Auto" & vbCrLf
    b = b & "Diagnostic Mode" & vbTab & "No" & vbCrLf
    b = b & "Stop Reason" & vbTab & "Pause in Communication Mode" & vbCrLf
    b = b & String$(60, "-") & vbCrLf
    b = b & "Site ID" & vbTab & vbCrLf
    b = b & "User ID" & vbTab & vbCrLf
    b = b & String$(60, "-") & vbCrLf
    b = b & "Begin" & vbTab & FormatDMY(beginT) & " " & Format$(beginT, "hh:mm:ss") & vbCrLf
    b = b & "End" & vbTab & FormatDMY(endT) & " " & Format$(endT, "hh:mm:ss") & vbCrLf
    b = b & "Sample Period(s)" & vbTab & CStr(period) & vbCrLf
    b = b & "Number of Records" & vbTab & CStr(n) & vbCrLf
    b = b & String$(60, "-") & vbCrLf
    b = b & "Sensor" & vbTab & "PID(ppb)" & vbCrLf
    b = b & "Sensor SN" & vbTab & vbCrLf
    b = b & "Measure Type" & vbTab & "Avg" & vbCrLf
    b = b & "Measurement Gas" & vbTab & "Isobutylene" & vbCrLf
    b = b & "Peak" & vbTab & "N/A" & vbCrLf
    b = b & "Min" & vbTab & "N/A" & vbCrLf
    b = b & "Average" & vbTab & "N/A" & vbCrLf & vbCrLf
    b = b & String$(60, "*") & vbCrLf
    b = b & "Datalog" & vbCrLf
    b = b & vbTab & vbTab & "PID(ppb)" & vbCrLf
    b = b & "Index" & vbTab & "Date/Time" & vbTab & "(Avg)" & vbCrLf
    For i = 1 To n
        b = b & Format$(i, "000") & vbTab & FormatDMY(times(i)) & " " & Format$(times(i), "hh:mm:ss") & vbTab & CStr(CLng(Round(vals(i), 0))) & vbCrLf
    Next i
    b = b & "Peak" & vbTab & vbTab & CStr(CLng(Round(mx, 0))) & vbCrLf
    b = b & "Min" & vbTab & vbTab & CStr(CLng(Round(mn, 0))) & vbCrLf
    b = b & "Average" & vbTab & vbTab & CStr(CLng(Round(avg, 0))) & vbCrLf
    BuildPPBRAE = b
End Function

Private Function BuildHCHO(ByRef times() As Date, ByRef vals() As Double, ByRef tH() As Double, _
                           ByRef hH() As Double, ByRef hasTH() As Boolean, ByRef hasH() As Boolean, _
                           ByVal n As Long, ByVal firstSec As Long) As String
    Dim b As String, i As Long
    Dim t As Date, sec As Long
    Dim ppm As String, mg As String, ts As String, hs As String, note As String
    Dim mgv As Double

    ' Later HCHO rows in the samples use :01 (sometimes :02). Keep that pattern.
    b = "Date & Time,Reading/ppm,Temperature/oC,Humidity/%rh,Reading/mg.m^-3,Notes" & vbCrLf
    For i = 1 To n
        t = times(i)
        If i > 1 Then
            ' times already include firstSec; peel it off so 09:50:32
            ' is not rounded up to 09:51, then stamp :01 like the samples.
            t = Int((CDbl(t) - firstSec / 86400#) * 1440# + 0.5) / 1440# + (1# / 86400#)
        End If
        If i = 1 Then note = "First Scheduled" Else note = "Scheduled"
        ppm = Format$(vals(i), "000.000")
        mgv = vals(i) * 1.23
        mg = Format$(mgv, "000.000")
        If hasTH(i) Then ts = Format$(tH(i), "00.00") Else ts = "00.00"
        If hasH(i) Then hs = Format$(hH(i), "00.00") Else hs = "00.00"
        b = b & FormatEN(t) & ", " & ppm & ", " & ts & ", " & hs & ", " & mg & "," & note & vbCrLf
    Next i
    b = b & "30-Dec-1899 00:00:00, 000.000, 00.00, 00.00, 000.000,Manual" & vbCrLf
    BuildHCHO = b
End Function

Private Function BuildAeroqual(ByRef times() As Date, ByRef vals() As Double, ByVal n As Long, _
                               ByVal gas As String, ByVal decimals As Long) As String
    Dim b As String, i As Long
    Dim d As Date
    Dim mon As String
    mon = ChrW$(&H6708)   ' 月, written later as Big5 A4 EB
    b = "Date Time, Monitor ID, Location ID, " & gas & "(ppm)" & vbCrLf
    For i = 1 To n
        d = times(i)
        b = b & Format$(Day(d), "00") & " " & CStr(Month(d)) & mon & " " & CStr(Year(d)) & " " & _
            Format$(d, "hh:mm") & ",1,1," & FormatNum(vals(i), decimals) & vbCrLf
    Next i
    BuildAeroqual = b
End Function

Private Function BuildRadon(ByRef times() As Date, ByRef vals() As Double, ByRef rh() As Double, _
                            ByRef hasRH() As Boolean, ByVal n As Long, ByVal interval As Double) As String
    Dim b As String, i As Long
    Dim d As Date
    Dim live As String, rhv As String
    Dim liveMin As Double

    liveMin = Round(interval * 1440# * 10, 0) / 10
    If liveMin <= 0 Then liveMin = 4.6
    live = Format$(liveMin, "0.0")

    b = "Test #" & vbTab & "Full Date" & vbTab & "Year" & vbTab & "Month" & vbTab & "Day" & vbTab & _
        "Hour" & vbTab & "Minute" & vbTab & "Total Counts" & vbTab & "Live Time [Minutes]" & vbTab & _
        "Relative Humidity [%]" & vbTab & "Pump Current [mA]" & vbTab & "Radon [Bq/m3]" & vbTab & _
        "Run #" & vbTab & "Cycle #" & vbTab & vbCrLf
    For i = 1 To n
        d = times(i)
        If hasRH(i) Then
            rhv = " " & CStr(CLng(Round(rh(i), 0)))
        Else
            rhv = " 0"
        End If
        b = b & CStr(i) & vbTab & Format$(d, "mm/dd/yy hh:mm") & vbTab & _
            " " & Format$(d, "yy") & vbTab & " " & Format$(d, "mm") & vbTab & " " & Format$(d, "dd") & vbTab & _
            " " & Format$(d, "hh") & vbTab & " " & Format$(d, "nn") & vbTab & _
            "0" & vbTab & live & vbTab & rhv & vbTab & " 50" & vbTab & _
            Format$(vals(i), "0.0000000") & vbTab & Format$(Month(d), "00") & vbTab & Format$(i, "00") & vbTab & vbCrLf
    Next i
    BuildRadon = b
End Function

' ------------------------------------------------------------
' Paths, IDs, times
' ------------------------------------------------------------

Private Function TargetPath(ByVal folderPath As String, ByVal job As Variant) As String
    Dim shortId As String, param As String, daySerial As Double, cat As Long
    Dim ext As String, dayTag As String
    shortId = CStr(job(0))
    cat = CLng(job(1))
    param = CStr(job(2))
    daySerial = CDbl(job(4))
    dayTag = Format$(CDate(daySerial), "yyyymmdd")
    Select Case cat
        Case 19: ext = ".xls"
        Case 10: ext = ".txt"
        Case 11: ext = ".tsv"
        Case Else: ext = ".csv"
    End Select
    TargetPath = folderPath & "(" & param & ") " & shortId & "\" & shortId & "-" & dayTag & ext
End Function

Private Function ParseEqId(ByVal s As String, ByRef cat As Long, ByRef unit As Long, ByRef shortId As String) As Boolean
    Dim rest As String, parts() As String
    s = UCase$(Trim$(s))
    If Left$(s, 6) <> "EM-EQ-" Then Exit Function
    rest = Mid$(s, 7)
    parts = Split(rest, "-")
    If UBound(parts) <> 1 Then Exit Function
    If Not IsNumeric(parts(0)) Then Exit Function
    If Not IsNumeric(parts(1)) Then Exit Function
    cat = CLng(parts(0))
    unit = CLng(parts(1))
    shortId = Format$(cat, "000") & "-" & CStr(unit)
    ParseEqId = True
End Function

Private Function ParamOf(ByVal cat As Long) As String
    Select Case cat
        Case 10: ParamOf = "TVOC"
        Case 11: ParamOf = "Rn"
        Case 13: ParamOf = "O3"
        Case 14: ParamOf = "NO2"
        Case 15: ParamOf = "H2S"
        Case 18: ParamOf = "PM10"
        Case 19: ParamOf = "CO2"
        Case 20: ParamOf = "HCHO"
    End Select
End Function

Private Function CatHasSeconds(ByVal cat As Long) As Boolean
    Select Case cat
        Case 10, 18, 19, 20: CatHasSeconds = True
    End Select
End Function

Private Function DetectInterval(ByVal ws As Worksheet, ByVal lastRow As Long) As Double
    Dim r As Long, n As Long, i As Long, j As Long
    Dim prev As Double, t As Double, tmp As Double
    Dim diffs() As Double, mid As Double
    ReDim diffs(1 To 200)
    prev = -1
    For r = FIRST_ROW To lastRow
        If IsNumberCell(ws.Cells(r, TIME_COL).Value2) Then
            t = CDbl(ws.Cells(r, TIME_COL).Value2)
            t = t - Int(t)
            If prev >= 0 Then
                mid = t - prev
                If mid < 0 Then mid = mid + 1
                If mid > 0 And mid <= 0.05 And n < 200 Then   ' up to ~72 min
                    n = n + 1
                    diffs(n) = mid
                End If
            End If
            prev = t
        End If
    Next r
    If n = 0 Then
        DetectInterval = DEFAULT_INTERVAL
        Exit Function
    End If
    ' median
    For i = 1 To n - 1
        For j = i + 1 To n
            If diffs(j) < diffs(i) Then
                tmp = diffs(i)
                diffs(i) = diffs(j)
                diffs(j) = tmp
            End If
        Next j
    Next i
    DetectInterval = diffs((n + 1) \ 2)
    If DetectInterval <= 0 Then DetectInterval = DEFAULT_INTERVAL
End Function

Private Function IsValidSheetDate(ByVal v As Variant) As Boolean
    ' Reject blanks, 0, and the 0/1/1900 placeholder that can sit above the data.
    If Not IsNumberCell(v) Then Exit Function
    If CDbl(v) < 2 Then Exit Function
    If Year(CDate(CDbl(v))) < 1990 Then Exit Function
    IsValidSheetDate = True
End Function

Private Function DateOfRow(ByVal ws As Worksheet, ByVal r As Long) As Date
    Dim v As Variant
    Dim i As Long
    ' Date is often only written once (A19). Walk upward and reuse it.
    For i = r To FIRST_ROW Step -1
        v = ws.Cells(i, DATE_COL).Value2
        If IsValidSheetDate(v) Then
            DateOfRow = CDate(Int(CDbl(v)))
            Exit Function
        End If
    Next i
    v = ws.Cells(r, TIME_COL).Value2
    If IsValidSheetDate(v) Then DateOfRow = CDate(Int(CDbl(v)))
End Function

Private Function TimeOfRow(ByVal ws As Worksheet, ByVal r As Long) As Date
    Dim v As Variant
    v = ws.Cells(r, TIME_COL).Value2
    If IsNumberCell(v) Then TimeOfRow = CDate(CDbl(v))
End Function

Private Function ColLetter(ByVal col As Long) As String
    Dim n As Long, s As String
    Do
        n = (col - 1) Mod 26
        s = Chr$(65 + n) & s
        col = (col - 1) \ 26
    Loop While col > 0
    ColLetter = s
End Function

Private Function PickFolder() As String
    Dim fd As FileDialog
    Dim startDir As String
    startDir = ThisWorkbook.Path
    If Len(startDir) > 0 Then
        If Right$(startDir, 1) <> "\" Then startDir = startDir & "\"
        startDir = startDir & "RAW"
    End If
    Set fd = Application.FileDialog(msoFileDialogFolderPicker)
    With fd
        .Title = "Select folder for exported RAW files"
        .AllowMultiSelect = False
        If Len(startDir) > 0 Then
            If Dir(startDir, vbDirectory) <> "" Then .InitialFileName = startDir
        End If
        If .Show = -1 Then PickFolder = .SelectedItems(1)
    End With
End Function

' ------------------------------------------------------------
' File writers and helpers
' ------------------------------------------------------------

Private Sub EnsureFolder(ByVal folderPath As String)
    Dim fso As Object
    Set fso = CreateObject("Scripting.FileSystemObject")
    If Not fso.FolderExists(folderPath) Then fso.CreateFolder folderPath
End Sub

Private Sub WriteTextFile(ByVal path As String, ByVal text As String, ByVal charset As String)
    Dim stm As Object
    Set stm = CreateObject("ADODB.Stream")
    stm.Type = 2
    stm.Charset = charset
    stm.Open
    stm.WriteText text
    If Dir(path) <> "" Then
        SetAttr path, vbNormal
        Kill path
    End If
    stm.SaveToFile path, 2
    stm.Close
End Sub

Private Sub WriteUtf8NoBom(ByVal path As String, ByVal text As String)
    Dim stm As Object, bin As Object
    Dim buf() As Byte
    Set stm = CreateObject("ADODB.Stream")
    stm.Type = 2
    stm.Charset = "utf-8"
    stm.Open
    stm.WriteText text
    stm.Position = 0
    stm.Type = 1
    If stm.Size >= 3 Then stm.Position = 3   ' skip BOM
    buf = stm.Read
    stm.Close
    Set bin = CreateObject("ADODB.Stream")
    bin.Type = 1
    bin.Open
    If Not IsEmpty(buf) Then bin.Write buf
    If Dir(path) <> "" Then
        SetAttr path, vbNormal
        Kill path
    End If
    bin.SaveToFile path, 2
    bin.Close
End Sub

Private Sub StatsD(ByRef v() As Double, ByVal n As Long, ByRef used As Variant, _
                   ByRef avg As Double, ByRef mn As Double, ByRef mx As Double, _
                   ByRef iMin As Long, ByRef iMax As Long)
    Dim i As Long, cnt As Long, s As Double, ok As Boolean
    iMin = 1
    iMax = 1
    For i = 1 To n
        ok = True
        If Not IsMissing(used) Then
            If Not IsObject(used) And Not IsArray(used) And TypeName(used) = "Boolean" Then
                ok = CBool(used)
            ElseIf IsArray(used) Then
                ok = CBool(used(i))
            End If
        End If
        If ok Then
            cnt = cnt + 1
            s = s + v(i)
            If cnt = 1 Then
                mn = v(i)
                mx = v(i)
                iMin = i
                iMax = i
            Else
                If v(i) < mn Then
                    mn = v(i)
                    iMin = i
                End If
                If v(i) > mx Then
                    mx = v(i)
                    iMax = i
                End If
            End If
        End If
    Next i
    If cnt > 0 Then avg = s / cnt
End Sub

Private Function ZTime(ByRef has() As Boolean, ByVal cnt As Long, ByVal idx As Long, ByRef times() As Date) As String
    If cnt = 0 Or idx < 1 Then Exit Function
    If has(idx) Then ZTime = Format$(times(idx), "hh:mm:ss")
End Function

Private Function ZDate(ByRef has() As Boolean, ByVal cnt As Long, ByVal idx As Long, ByRef times() As Date) As String
    If cnt = 0 Or idx < 1 Then Exit Function
    If has(idx) Then ZDate = Format$(times(idx), "dd/mm/yyyy")
End Function

Private Function FormatNum(ByVal x As Double, ByVal dec As Long) As String
    Select Case dec
        Case 0: FormatNum = CStr(CLng(Round(x, 0)))
        Case 1: FormatNum = Format$(x, "0.0")
        Case 2: FormatNum = Format$(x, "0.00")
        Case Else: FormatNum = Format$(x, "0.000")
    End Select
End Function

Private Function TrimNum(ByVal x As Double, ByVal dec As Long) As String
    Dim s As String
    s = Format$(x, "0." & String$(dec, "0"))
    Do While Right$(s, 1) = "0" And InStr(s, ".") > 0
        s = Left$(s, Len(s) - 1)
    Loop
    If Right$(s, 1) = "." Then s = Left$(s, Len(s) - 1)
    TrimNum = s
End Function

Private Function FormatDuration(ByVal d As Double) As String
    Dim sec As Long, dd As Long, hh As Long, mm As Long, ss As Long
    If d < 0 Then d = 0
    sec = CLng(Round(d * 86400#, 0))
    dd = sec \ 86400
    sec = sec - dd * 86400
    hh = sec \ 3600
    sec = sec - hh * 3600
    mm = sec \ 60
    ss = sec - mm * 60
    FormatDuration = CStr(dd) & ":" & Format$(hh, "00") & ":" & Format$(mm, "00") & ":" & Format$(ss, "00")
End Function

Private Function FormatDurationAM(ByVal d As Double) As String
    Dim sec As Long, dd As Long, hh As Long, mm As Long, ss As Long
    If d < 0 Then d = 0
    sec = CLng(Round(d * 86400#, 0))
    dd = sec \ 86400
    sec = sec - dd * 86400
    hh = sec \ 3600
    sec = sec - hh * 3600
    mm = sec \ 60
    ss = sec - mm * 60
    FormatDurationAM = Format$(dd, "00") & ":" & Format$(hh, "00") & ":" & Format$(mm, "00") & ":" & Format$(ss, "00")
End Function

Private Function FormatInterval(ByVal interval As Double) As String
    Dim sec As Long, mm As Long, ss As Long
    sec = CLng(Round(interval * 86400#, 0))
    mm = sec \ 60
    ss = sec - mm * 60
    FormatInterval = Format$(mm, "00") & ":" & Format$(ss, "00")
End Function

Private Function MinuteOffset(ByVal interval As Double) As Long
    Dim half As Long
    ' Plus/minus half the log interval, in minutes (5 min -> -2 to +2).
    half = CLng(Round(interval * 1440# / 2#, 0)) - 1
    If half < 1 Then
        MinuteOffset = 0
        Exit Function
    End If
    MinuteOffset = Int(Rnd * (2 * half + 1)) - half
End Function

Private Function FormatDMY(ByVal d As Date) As String
    FormatDMY = CStr(Day(d)) & "/" & CStr(Month(d)) & "/" & CStr(Year(d))
End Function

Private Function FormatEN(ByVal d As Date) As String
    Dim months As Variant
    months = Array("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    FormatEN = Format$(Day(d), "00") & "-" & months(Month(d)) & "-" & CStr(Year(d)) & " " & Format$(d, "hh:mm:ss")
End Function

Private Function LabelOf(ByVal x As Variant) As String
    If IsError(x) Then Exit Function
    If IsEmpty(x) Then Exit Function
    LabelOf = Trim$(CStr(x))
End Function

Private Function IsNumberCell(ByVal v As Variant) As Boolean
    If IsError(v) Then Exit Function
    If IsEmpty(v) Then Exit Function
    Select Case VarType(v)
        Case vbDouble, vbSingle, vbInteger, vbLong, vbCurrency, vbDecimal, vbDate
            IsNumberCell = True
        Case vbString
            If Len(Trim$(v)) > 0 Then IsNumberCell = IsNumeric(v)
    End Select
End Function
