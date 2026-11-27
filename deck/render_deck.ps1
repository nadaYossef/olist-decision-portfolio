
$ErrorActionPreference = 'Stop'
$folder = $PSScriptRoot
$path = Join-Path $folder 'olist_executive_deck.pptx'
$pdf = Join-Path $folder 'olist_executive_deck.pdf'
$powerpoint = New-Object -ComObject PowerPoint.Application
$presentation = $null
try {
    $presentation = $powerpoint.Presentations.Open($path, -1, 0, 0)
    $presentation.SaveAs($pdf, 32)
    Write-Output "Rendered $($presentation.Slides.Count) slides to $pdf"
} finally {
    if ($presentation) { $presentation.Close() }
    $powerpoint.Quit()
}
