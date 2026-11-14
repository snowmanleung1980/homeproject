Attribute VB_Name = "modFillMissing"
Option Explicit

' ============================================================
' Project missing data in sheet "RAW"
'   Columns : C (PM10), D (CO2), E (T), F (H), G (CO), H (VOC), I (O3), J (HCHO),
'             AA, AB, AC, AD (NO2)
'   Decimals: C, I, J, AA..AD = 3     D, H = 0     E, F, G = 1
'   Rows    : from row 19 down to the last row that has a time in column B
'
' Time series (from the filter labels in AH:AO, the same labels Output uses):
'   The series STARTS at the first row labelled "A" and ENDS at the last
'   labelled row (D or C, whichever comes last).
'   Row 4 of AH / AJ / AL / AN holds the sampling point (SP) of each label column.
'   Blank or 0 = that sampling point is not in use -> not processed.
'     C..J         : label columns AH, AJ, AL, AN that are in use
'                    (earliest A .. latest D/C of them)
'     AA..AD (NO2) : row 15 of the column gives its SP; it is processed only if
'                    that SP is in use in row 4, using the NO2 label column next
'                    to it (AH->AI, AJ->AK, AL->AM, AN->AO)
'
' Fill rule (only blank cells inside the series; existing values incl. 0 are kept):
'   - blank between two existing values -> linear interpolation over time (col B)
'   - blank before the first / after the last existing value of the series
'                                       -> average of the existing values of the
'                                          series x random (1 +/- RANDOM_PCT)
'   - series without any value          -> left alone
'   Result is rounded to the decimal places of its column (see above).
'   Column AE of each filled row lists the filled columns, e.g. "I, AA".
'
' Macros:
'   FillMissingData  - fill the gaps and mark column AE
'   ClearFilledMarks - clear the marks in column AE (filled values are kept)
'   UndoFilledData   - clear the filled cells named in AE and the marks
' ============================================================

Private Const SHEET_NAME As String = "RAW"
Private Const FIRST_ROW As Long = 19
Private Const TIME_COL As String = "B"
Private Const MARK_COL As String = "AE"

' Start/end fill = average x (1 +/- RANDOM_PCT).  0.2 = +/-20 %
Private Const RANDOM_PCT As Double = 0.2

Public Sub FillMissingData()
    Dim ws As Worksheet
    Dim cols As Variant, labelCols As Variant
    Dim lastRow As Long, n As Long
    Dim tt() As Double, ok() As Boolean
    Dim marks() As String
    Dim nInterp() As Long, nEdge() As Long
    Dim k As Long, i As Long
    Dim oldScreen As Boolean, oldEvents As Boolean, oldCalc As XlCalculation
    Dim oldExpand As Boolean
    Dim msg As String, total As Long
    Dim errMsg As String, lc As String
    Dim noMap As String, noSeries As String
    Dim doIt As Boolean

    On Error Resume Next
    Set ws = ThisWorkbook.Worksheets(SHEET_NAME)
    On Error GoTo 0
    If ws Is Nothing Then
        MsgBox "Sheet """ & SHEET_NAME & """ not found.", vbCritical, "Fill missing data"
        Exit Sub
    End If

    lastRow = ws.Cells(ws.Rows.Count, TIME_COL).End(xlUp).Row
    If lastRow < FIRST_ROW Then
        MsgBox "No time data found in column " & TIME_COL & " from row " & FIRST_ROW & ".", vbExclamation, "Fill missing data"
        Exit Sub
    End If
    n = lastRow - FIRST_ROW + 1

    cols = Array("C", "D", "E", "F", "G", "H", "I", "J", "AA", "AB", "AC", "AD")
    ReDim nInterp(0 To UBound(cols))
    ReDim nEdge(0 To UBound(cols))
    ReDim marks(1 To n)

    oldScreen = Application.ScreenUpdating
    oldEvents = Application.EnableEvents
    oldCalc = Application.Calculation
    oldExpand = Application.AutoCorrect.AutoExpandListRange

    On Error GoTo EH
    Application.AutoCorrect.AutoExpandListRange = False   ' keep table RAW at A:AD when writing column AE
    Application.ScreenUpdating = False
    Application.EnableEvents = False
    Application.Calculation = xlCalculationManual

    Randomize
    BuildTimeLine ws, lastRow, tt, ok

    For k = 0 To UBound(cols)
        doIt = False
        If Not IsNO2Col(CStr(cols(k))) Then
            ' C..J: every sampling point that is switched on in row 4 of AH/AJ/AL/AN
            labelCols = ActiveLabelCols(ws)
            If IsArray(labelCols) Then doIt = True
        Else
            ' NO2: the sampling point (SP) of this column must be switched on in row 4
            lc = NO2WindowCol(ws, CStr(cols(k)))
            If Len(lc) > 0 Then
                labelCols = Array(lc)
                doIt = True
            Else
                noMap = noMap & cols(k) & " "
            End If
        End If

        If doIt Then
            If Not FillSeries(ws, CStr(cols(k)), n, tt, ok, labelCols, marks, nInterp(k), nEdge(k)) Then
                noSeries = noSeries & cols(k) & " "
            End If
        Else
            If Not IsNO2Col(CStr(cols(k))) Then noMap = noMap & cols(k) & " "
        End If
    Next k

    ' write marks to column AE (append to existing text if any)
    For i = 1 To n
        If Len(marks(i)) > 0 Then
            With ws.Cells(FIRST_ROW + i - 1, MARK_COL)
                If Len(CStr(.Value2)) > 0 Then
                    .Value2 = CStr(.Value2) & " | " & marks(i)
                Else
                    .Value2 = marks(i)
                End If
            End With
        End If
    Next i

Cleanup:
    On Error Resume Next
    Application.AutoCorrect.AutoExpandListRange = oldExpand
    Application.Calculation = oldCalc
    Application.EnableEvents = oldEvents
    Application.ScreenUpdating = oldScreen
    On Error GoTo 0

    If Len(errMsg) > 0 Then
        MsgBox "Fill failed:" & vbCrLf & errMsg, vbCritical, "Fill missing data"
        Exit Sub
    End If

    msg = "Rows " & FIRST_ROW & " - " & lastRow & vbCrLf & vbCrLf
    For k = 0 To UBound(cols)
        total = total + nInterp(k) + nEdge(k)
        msg = msg & "Column " & cols(k) & " : " & (nInterp(k) + nEdge(k)) & " filled" & _
              "  (interpolated " & nInterp(k) & ", start/end average " & nEdge(k) & ")" & vbCrLf
    Next k
    msg = msg & vbCrLf & "Total filled: " & total & vbCrLf & "Marked in column " & MARK_COL & "."
    If Len(noMap) > 0 Then
        msg = msg & vbCrLf & vbCrLf & "Not processed (sampling point not in use): " & Trim$(noMap) & vbCrLf & _
              "-> row 4 of AH/AJ/AL/AN is blank or 0, or row 15 of the column has no SP"
    End If
    If Len(noSeries) > 0 Then
        msg = msg & vbCrLf & vbCrLf & "No series (no A..D label or no data): " & Trim$(noSeries)
    End If
    MsgBox msg, vbInformation, "Fill missing data"
    Exit Sub

EH:
    errMsg = Err.Description
    Resume Cleanup
End Sub

Public Sub ClearFilledMarks()
    Dim ws As Worksheet
    Dim lastRow As Long, lastMark As Long
    On Error Resume Next
    Set ws = ThisWorkbook.Worksheets(SHEET_NAME)
    On Error GoTo 0
    If ws Is Nothing Then Exit Sub

    lastRow = ws.Cells(ws.Rows.Count, TIME_COL).End(xlUp).Row
    lastMark = ws.Cells(ws.Rows.Count, MARK_COL).End(xlUp).Row
    If lastMark > lastRow Then lastRow = lastMark
    If lastRow < FIRST_ROW Then Exit Sub

    ws.Range(MARK_COL & FIRST_ROW & ":" & MARK_COL & lastRow).ClearContents
    MsgBox "Marks in " & MARK_COL & FIRST_ROW & ":" & MARK_COL & lastRow & " cleared." & vbCrLf & _
           "(Filled values are kept.)", vbInformation, "Fill missing data"
End Sub

' Undo a previous FillMissingData: clear the cells listed in column AE and the marks.
' Only cells named in AE are cleared, original imported data is never touched.
' Use it before running FillMissingData again (or before re-importing data).
Public Sub UndoFilledData()
    Dim ws As Worksheet
    Dim lastRow As Long, r As Long, p As Long, t As Long
    Dim parts() As String, toks() As String
    Dim s As String, cnt As Long

    On Error Resume Next
    Set ws = ThisWorkbook.Worksheets(SHEET_NAME)
    On Error GoTo 0
    If ws Is Nothing Then Exit Sub

    lastRow = ws.Cells(ws.Rows.Count, MARK_COL).End(xlUp).Row
    If lastRow < FIRST_ROW Then
        MsgBox "No marks found in column " & MARK_COL & ".", vbInformation, "Fill missing data"
        Exit Sub
    End If

    For r = FIRST_ROW To lastRow
        s = Trim$(CStr(ws.Cells(r, MARK_COL).Value2))
        If Len(s) > 0 Then
            parts = Split(s, "|")
            For p = LBound(parts) To UBound(parts)
                toks = Split(Replace(parts(p), " ", ""), ",")
                For t = LBound(toks) To UBound(toks)
                    Select Case toks(t)
                        Case "C", "D", "E", "F", "G", "H", "I", "J", "AA", "AB", "AC", "AD"
                            ws.Range(toks(t) & r).ClearContents
                            cnt = cnt + 1
                    End Select
                Next t
            Next p
            ws.Cells(r, MARK_COL).ClearContents
        End If
    Next r

    MsgBox cnt & " filled cell(s) cleared, marks removed.", vbInformation, "Fill missing data"
End Sub

' ------------------------------------------------------------
' Time line in days from the first row; unwraps midnight.
' ok(i) = False when column B of that row has no valid time.
' ------------------------------------------------------------
Private Sub BuildTimeLine(ByVal ws As Worksheet, ByVal lastRow As Long, _
                          ByRef tt() As Double, ByRef ok() As Boolean)
    Dim v As Variant
    Dim n As Long, i As Long
    Dim t As Double, prev As Double, offset As Double
    Dim havePrev As Boolean

    n = lastRow - FIRST_ROW + 1
    ReDim tt(1 To n)
    ReDim ok(1 To n)

    v = ws.Range(TIME_COL & FIRST_ROW & ":" & TIME_COL & lastRow).Value2
    For i = 1 To n
        If IsNumberCell(v(i, 1)) Then
            t = CDbl(v(i, 1))
            t = t - Int(t)                       ' time of day only
            If havePrev Then
                If t + offset < prev - 0.5 Then offset = offset + 1     ' passed midnight
            End If
            tt(i) = t + offset
            prev = tt(i)
            havePrev = True
            ok(i) = True
        End If
    Next i
End Sub

' ------------------------------------------------------------
' Fill one data column inside its time series.
'   series start = first row that carries a label (A) in any of labelCols
'   series end   = last row that carries a label (D / C) in any of labelCols
' Returns False when no series / no existing data was found.
' ------------------------------------------------------------
Private Function FillSeries(ByVal ws As Worksheet, ByVal col As String, ByVal n As Long, _
                            ByRef tt() As Double, ByRef ok() As Boolean, ByVal labelCols As Variant, _
                            ByRef marks() As String, ByRef nInterp As Long, ByRef nEdge As Long) As Boolean
    Dim v As Variant, lab As Variant
    Dim k As Long, i As Long, j As Long
    Dim sIdx As Long, eIdx As Long
    Dim cnt As Long, sum As Double, avg As Double
    Dim prevIdx() As Long, nextIdx() As Long
    Dim p As Long, q As Long
    Dim x As Double

    v = ws.Range(col & FIRST_ROW & ":" & col & (FIRST_ROW + n - 1)).Value2

    ' --- series start / end from the label columns
    For k = LBound(labelCols) To UBound(labelCols)
        lab = ws.Range(labelCols(k) & FIRST_ROW & ":" & labelCols(k) & (FIRST_ROW + n - 1)).Value2
        For i = 1 To n
            If Len(LabelOf(lab(i, 1))) > 0 Then
                If sIdx = 0 Or i < sIdx Then sIdx = i
                Exit For
            End If
        Next i
        For i = n To 1 Step -1
            If Len(LabelOf(lab(i, 1))) > 0 Then
                If i > eIdx Then eIdx = i
                Exit For
            End If
        Next i
    Next k
    If sIdx = 0 Then Exit Function

    ' --- average of the existing values in the series, previous / next value index
    ReDim prevIdx(1 To n)
    ReDim nextIdx(1 To n)
    p = 0
    For i = sIdx To eIdx
        If IsNumberCell(v(i, 1)) Then
            p = i
            cnt = cnt + 1
            sum = sum + CDbl(v(i, 1))
        End If
        prevIdx(i) = p
    Next i
    If cnt = 0 Then Exit Function
    avg = sum / cnt

    q = 0
    For i = eIdx To sIdx Step -1
        If IsNumberCell(v(i, 1)) Then q = i
        nextIdx(i) = q
    Next i

    ' --- fill the blanks
    For i = sIdx To eIdx
        If Not IsNumberCell(v(i, 1)) Then
            p = prevIdx(i)
            q = nextIdx(i)
            If p > 0 And q > 0 Then
                ' gap between two existing values -> linear interpolation over time
                If Not (ok(i) And ok(p) And ok(q)) Then GoTo NextRow
                If tt(q) = tt(p) Then
                    x = CDbl(v(p, 1))
                Else
                    x = CDbl(v(p, 1)) + (CDbl(v(q, 1)) - CDbl(v(p, 1))) * (tt(i) - tt(p)) / (tt(q) - tt(p))
                End If
                nInterp = nInterp + 1
            Else
                ' start / end of the series -> average of the series +/- RANDOM_PCT
                x = avg * (1 + (Rnd * 2 - 1) * RANDOM_PCT)
                nEdge = nEdge + 1
            End If

            x = Application.WorksheetFunction.Round(x, DecimalsOf(col))
            With ws.Cells(FIRST_ROW + i - 1, col)
                .Value2 = x
                .NumberFormat = FormatOf(col)
            End With
            If Len(marks(i)) > 0 Then marks(i) = marks(i) & ", "
            marks(i) = marks(i) & col
        End If
NextRow:
    Next i

    FillSeries = True
End Function

' NO2 columns follow the NO2 label columns; every other column (C..J) follows
' the sampling points in use (same logic as column I).
Private Function IsNO2Col(ByVal col As String) As Boolean
    Select Case col
        Case "AA", "AB", "AC", "AD": IsNO2Col = True
    End Select
End Function

' Decimal places of the filled value, per column
'   C, I, J, AA..AD : 3     D, H : 0     E, F, G : 1
Private Function DecimalsOf(ByVal col As String) As Long
    Select Case col
        Case "D", "H": DecimalsOf = 0
        Case "E", "F", "G": DecimalsOf = 1
        Case Else: DecimalsOf = 3
    End Select
End Function

Private Function FormatOf(ByVal col As String) As String
    Select Case DecimalsOf(col)
        Case 0: FormatOf = "0"
        Case 1: FormatOf = "0.0"
        Case Else: FormatOf = "0.000"
    End Select
End Function

' Row 4 of AH / AJ / AL / AN holds the sampling point (SP01, SP02 ...) of that
' label column. Blank or 0 = sampling point not in use -> not processed.
Private Function SPInUse(ByVal ws As Worksheet, ByVal labelCol As String) As Boolean
    Dim s As String
    s = LabelOf(ws.Range(labelCol & "4").Value2)
    SPInUse = (Len(s) > 0 And s <> "0")
End Function

' O3 (I): the label columns (AH/AJ/AL/AN) whose sampling point is in use.
' Returns Empty when none is in use.
Private Function ActiveLabelCols(ByVal ws As Worksheet) As Variant
    Dim all As Variant, res() As String
    Dim k As Long, c As Long

    all = Array("AH", "AJ", "AL", "AN")
    ReDim res(0 To UBound(all))
    For k = 0 To UBound(all)
        If SPInUse(ws, CStr(all(k))) Then
            res(c) = all(k)
            c = c + 1
        End If
    Next k
    If c = 0 Then Exit Function
    ReDim Preserve res(0 To c - 1)
    ActiveLabelCols = res
End Function

' NO2 (AA..AD): sampling point (SP..) shown in row 15 of the column, matched with
' row 4 of AH/AJ/AL/AN. Returns the NO2 label column (AI/AK/AM/AO) next to it,
' or "" when the column has no SP or its sampling point is not in use.
Private Function NO2WindowCol(ByVal ws As Worksheet, ByVal col As String) As String
    Dim sp As String, spCols As Variant, nxt As Variant
    Dim k As Long

    sp = LabelOf(ws.Range(col & "15").Value2)
    If Len(sp) = 0 Or sp = "0" Then Exit Function

    spCols = Array("AH", "AJ", "AL", "AN")
    nxt = Array("AI", "AK", "AM", "AO")
    For k = 0 To 3
        If SPInUse(ws, CStr(spCols(k))) Then
            If StrComp(LabelOf(ws.Range(spCols(k) & "4").Value2), sp, vbTextCompare) = 0 Then
                NO2WindowCol = nxt(k)
                Exit Function
            End If
        End If
    Next k
End Function

Private Function LabelOf(ByVal x As Variant) As String
    If IsError(x) Then Exit Function
    If IsEmpty(x) Then Exit Function
    LabelOf = Trim$(CStr(x))
End Function

' True when the cell holds a real number (blank, "", text and errors are "missing")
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
