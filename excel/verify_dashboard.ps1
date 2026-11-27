param(
    [string]$WorkbookPath = (Join-Path $PSScriptRoot 'olist_dashboard.xlsx'),
    [string]$RenderDirectory = $PSScriptRoot
)
$ErrorActionPreference = 'Stop'
$WorkbookPath = (Resolve-Path -LiteralPath $WorkbookPath).Path
$RenderDirectory = (Resolve-Path -LiteralPath $RenderDirectory).Path
$checksPath = [IO.Path]::ChangeExtension($WorkbookPath,'.qa.json')
$expected = Get-Content -Raw -LiteralPath $checksPath | ConvertFrom-Json -AsHashtable
$historical = @('Dashboard_Executive','Dashboard_Delivery','Dashboard_Customer')
$pdfNames = @('preview_executive.pdf','preview_delivery.pdf','preview_customer.pdf')
$x = New-Object -ComObject Excel.Application
$x.DisplayAlerts = $false
$x.ScreenUpdating = $false
$x.AskToUpdateLinks = $false
$wb = $null
try {
    $wb = $x.Workbooks.Open($WorkbookPath,0,$false)
    $e = $wb.Worksheets.Item('Dashboard_Executive')
    $passed = 0
    foreach ($key in $expected.Keys) {
        $selection = $key.Split('|')
        $e.Range('B5').Value2 = $selection[0]
        $e.Range('K5').Value2 = $selection[1]
        $e.Range('Q5').Value2 = $selection[2]
        $x.CalculateFull()
        foreach ($sheet in $expected[$key].Keys) {
            $s = $wb.Worksheets.Item($sheet)
            foreach ($cell in $expected[$key][$sheet].Keys) {
                $test = $expected[$key][$sheet][$cell]
                $actual = $s.Range($cell).Value2
                if ($test -is [ValueType]) {
                    if ($null -eq $actual -or [math]::Abs([double]$actual - [double]$test) -gt 0.000001) {
                        throw "$key $sheet $cell expected $test, got $actual"
                    }
                } elseif ("$test" -cne "$actual") {
                    throw "$key $sheet $cell expected $test, got $actual"
                }
                $passed++
            }
        }
        Write-Output "Verified $key against DuckDB values"
    }
    # Test a controlled empty cohort and restore the released snapshot.
    $e.Range('B5').Value2 = '2017-01'
    $e.Range('K5').Value2 = 'AC'
    $e.Range('Q5').Value2 = 'Multiple categories'
    $x.CalculateFull()
    if ($e.Range('B10').Value2 -eq 0 -and ([string]$e.Range('R10').Value2).Length -ne 0) {throw 'Empty filter returned a rate.'}
    foreach ($address in @('B5','K5','Q5')) {$e.Range($address).Value2='All'}
    $x.CalculateFullRebuild()

    $errorCount=0
    foreach ($sheet in $wb.Worksheets) {
        # Excel 16 is the xlErrors bitmask. No matching cells raises Excel's normal 1004.
        foreach ($type in @(-4123,2)) {
            $errorCells=$null
            try { $errorCells=$sheet.UsedRange.SpecialCells($type,16) } catch {}
            if ($null -ne $errorCells) {Write-Output "$($sheet.Name): $($errorCells.Address())"; $errorCount += $errorCells.Count}
        }
    }
    if ($errorCount -gt 0){throw "$errorCount formula or literal error cells"}
    $e.Activate()
    $e.Range('A1').Select()
    $wb.Save()
    for ($i = 0; $i -lt $historical.Count; $i++) {
        $sheet = $wb.Worksheets.Item($historical[$i])
        $sheet.ExportAsFixedFormat(0,(Join-Path $RenderDirectory $pdfNames[$i]))
        $chartCount = $sheet.ChartObjects().Count
        Write-Output "$($sheet.Name) native charts $chartCount"
    }
    $orderCount = $wb.Worksheets.Item('Data_Orders').ListObjects.Item('OrdersData').ListRows.Count
    Write-Output "Excel recalculated $passed scenario checks with zero detected errors; OrdersData contains $orderCount rows."
    $wb.Close($false)
    $wb = $null
} finally {
    if ($null -ne $wb) { $wb.Close($false) }
    $x.Quit()
}
