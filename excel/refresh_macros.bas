Attribute VB_Name = "OlistReportMacros"
Option Explicit

' Import into a separate .xlsm copy. The Python pipeline rebuilds the DuckDB snapshot.
' RefreshAll asks Excel to refresh any connections that you add, waits for work to finish,
' recalculates the workbook, and records the result in a Log tab.
Public Sub RefreshAll()
    On Error GoTo RefreshFailed
    AddLog "Refresh", "Started"
    ThisWorkbook.RefreshAll
    Application.CalculateUntilAsyncQueriesDone
    Application.CalculateFull
    AddLog "Refresh", "Completed"
    Exit Sub

RefreshFailed:
    RecordFailure "Refresh", Err.Description
End Sub

' Assign this public procedure to a worksheet shape or button.
' Print settings on the dashboard sheets are retained in the PDF copies.
Public Sub ExportDashboardsPDF()
    Dim sheetNames As Variant
    Dim sheetName As Variant
    Dim outputFile As String
    Dim batchStamp As String
    On Error GoTo ExportFailed
    If Len(ThisWorkbook.Path) = 0 Then
        Err.Raise vbObjectError + 101, "ExportDashboardsPDF", "Save this workbook before exporting."
    End If
    Application.Calculate
    sheetNames = Array("Dashboard_Executive", "Dashboard_Delivery", "Dashboard_Customer")
    batchStamp = Format$(Now, "yyyymmdd_hhnnss")
    For Each sheetName In sheetNames
        outputFile = ThisWorkbook.Path & Application.PathSeparator & CStr(sheetName) & "_" & batchStamp & ".pdf"
        ThisWorkbook.Worksheets(CStr(sheetName)).ExportAsFixedFormat Type:=xlTypePDF, Filename:=outputFile, IgnorePrintAreas:=False
        AddLog "Export", outputFile
    Next sheetName
    Exit Sub

ExportFailed:
    RecordFailure "Export", Err.Description
End Sub

' Append a timestamp and message. The log is created on first use.
Private Sub AddLog(ByVal operation As String, ByVal message As String)
    Dim logSheet As Worksheet
    Dim nextRow As Long
    On Error Resume Next
    Set logSheet = ThisWorkbook.Worksheets("Log")
    On Error GoTo 0
    If logSheet Is Nothing Then
        Set logSheet = ThisWorkbook.Worksheets.Add(After:=ThisWorkbook.Worksheets(ThisWorkbook.Worksheets.Count))
        logSheet.Name = "Log"
        logSheet.Range("A1").Value = "Timestamp"
        logSheet.Range("B1").Value = "Operation"
        logSheet.Range("C1").Value = "Result"
        logSheet.Range("A1:C1").Font.Bold = True
        logSheet.Columns("A").ColumnWidth = 22
        logSheet.Columns("B").ColumnWidth = 19
        logSheet.Columns("C").ColumnWidth = 75
    End If
    nextRow = logSheet.Cells(logSheet.Rows.Count, "A").End(xlUp).Row + 1
    logSheet.Cells(nextRow, "A").Value = Now
    logSheet.Cells(nextRow, "A").NumberFormat = "yyyy-mm-dd hh:mm:ss"
    logSheet.Cells(nextRow, "B").Value = operation
    logSheet.Cells(nextRow, "C").Value = message
End Sub

' Preserve the original error even if the worksheet is protected or logging fails.
Private Sub RecordFailure(ByVal operation As String, ByVal message As String)
    On Error Resume Next
    AddLog operation, "FAILED - " & message
    MsgBox operation & " failed. " & message, vbExclamation, "Olist report"
End Sub
