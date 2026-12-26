#Requires -Version 7.0
# Only pure geometry is tested. No Unity or installed plugin is needed.
$ErrorActionPreference = 'Stop'
$sources = @(
    (Join-Path $PSScriptRoot '..\..\src\plugin\ReportSize.cs')
    (Join-Path $PSScriptRoot 'ReportSizeTests.cs')
)
Add-Type -Path $sources
[ReportSizeTests]::Run()
