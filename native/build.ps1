[CmdletBinding()]
param([string]$OutputPath = (Join-Path $PSScriptRoot 'DeskCourier.exe'))
$ErrorActionPreference='Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
if (!(Test-Path -LiteralPath $compiler)) { throw "Windows x64 with .NET Framework 4.8 is required." }
$flags = @('/nologo','/target:winexe','/optimize+','/platform:x64','/warn:4','/utf8output','/codepage:65001',"/out:$OutputPath")
foreach ($ref in @('System.Web.Extensions.dll','WPF\UIAutomationClient.dll','WPF\UIAutomationTypes.dll','WPF\WindowsBase.dll')) {
    $flags += "/reference:$(Join-Path $framework $ref)"
}
$files = @('Desktop.cs','Panel.cs','Host.cs') | ForEach-Object { Join-Path $PSScriptRoot $_ }
& $compiler @flags @files
if ($LASTEXITCODE -ne 0) { throw 'DeskCourier build failed' }
