Attribute VB_Name = "rdb"
Option Explicit

'==========================================================
' RAW file registry helpers (IAQ.db)
' Windows x64 + Excel VBA7 64-bit ONLY
'
' Phase 1: metadata + file registry.
' Full per-brand timeseries parse comes later.
'
' Requires module: edb.bas
' No line-continuation characters are used.
'==========================================================

Public Function ParseRawFileName(ByVal fileName As String, ByRef shortId As String, ByRef loggingDate As String) As Boolean

    Dim baseName As String
    Dim parts() As String
    Dim i As Long
    Dim token As String
    Dim dateToken As String

    ParseRawFileName = False
    shortId = ""
    loggingDate = ""

    baseName = fileName
    i = InStrRev(baseName, "\")
    If i > 0 Then baseName = Mid$(baseName, i + 1)
    i = InStrRev(baseName, "/")
    If i > 0 Then baseName = Mid$(baseName, i + 1)
    i = InStrRev(baseName, ".")
    If i > 0 Then baseName = Left$(baseName, i - 1)

    baseName = Replace(baseName, "EM-EQ-", "", 1, -1, vbTextCompare)
    parts = Split(baseName, "-")

    If UBound(parts) < 2 Then Exit Function

    If Not IsNumeric(parts(0)) Then Exit Function
    If Not IsNumeric(parts(1)) Then Exit Function

    shortId = parts(0) & "-" & parts(1)

    'Prefer first 8-digit yyyymmdd token after the unit id.
    For i = 2 To UBound(parts)
        token = parts(i)
        dateToken = Left$(token, 8)
        If Len(dateToken) = 8 And IsNumeric(dateToken) Then
            loggingDate = dateToken
            ParseRawFileName = True
            Exit Function
        End If
        If Len(token) = 4 And IsNumeric(token) Then
            loggingDate = token
            ParseRawFileName = True
            Exit Function
        End If
    Next i

End Function

Public Function GuessParameterFromPath(ByVal filePath As String) As String

    Dim upperPath As String

    upperPath = UCase$(filePath)

    If InStr(1, upperPath, "(PM10)", vbTextCompare) > 0 Then GuessParameterFromPath = "PM10": Exit Function
    If InStr(1, upperPath, "(CO2)", vbTextCompare) > 0 Then GuessParameterFromPath = "CO2": Exit Function
    If InStr(1, upperPath, "(TVOC)", vbTextCompare) > 0 Then GuessParameterFromPath = "TVOC": Exit Function
    If InStr(1, upperPath, "(O3)", vbTextCompare) > 0 Then GuessParameterFromPath = "O3": Exit Function
    If InStr(1, upperPath, "(HCHO)", vbTextCompare) > 0 Then GuessParameterFromPath = "HCHO": Exit Function
    If InStr(1, upperPath, "(NO2)", vbTextCompare) > 0 Then GuessParameterFromPath = "NO2": Exit Function
    If InStr(1, upperPath, "(RN)", vbTextCompare) > 0 Then GuessParameterFromPath = "Rn": Exit Function
    If InStr(1, upperPath, "(H2S)", vbTextCompare) > 0 Then GuessParameterFromPath = "H2S": Exit Function

End Function

Public Function GuessFormatFamily(ByVal parameter As String, ByVal filePath As String) As String

    Dim ext As String
    Dim i As Long

    i = InStrRev(filePath, ".")
    If i > 0 Then ext = LCase$(Mid$(filePath, i + 1))

    Select Case UCase$(parameter)
        Case "PM10"
            GuessFormatFamily = "AM520"
        Case "CO2"
            GuessFormatFamily = "LogDat2"
        Case "TVOC"
            GuessFormatFamily = "ppbRAE"
        Case "O3", "NO2", "H2S"
            GuessFormatFamily = "Aeroqual"
        Case "HCHO"
            GuessFormatFamily = "PPMTechnology"
        Case "RN"
            GuessFormatFamily = "RadonTSV"
        Case Else
            GuessFormatFamily = UCase$(ext)
    End Select

End Function

Public Function ShortIdToEquipmentNo(ByVal shortId As String) As String

    Dim rows As Collection
    Dim candidate As String

    candidate = "EM-EQ-" & shortId
    Set rows = QueryRows("SELECT equipment_no FROM equipment WHERE equipment_no = ? OR equipment_no LIKE ? LIMIT 1;", Array(UCase$(candidate), "%-" & shortId))

    If rows.Count >= 2 Then
        If Not IsNull(rows(2)(0)) Then ShortIdToEquipmentNo = CStr(rows(2)(0))
    End If

End Function

Public Function RawFileExists(ByVal rawFileId As Long) As Boolean

    Dim rows As Collection

    Set rows = QueryRows("SELECT raw_file_id FROM raw_file WHERE raw_file_id = ?;", Array(rawFileId))
    RawFileExists = (rows.Count >= 2)

End Function
