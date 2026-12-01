# Builds and runs the pure C++ offline tests with MSVC. usage: powershell -NoProfile -File tests/build_cpp_tests.ps1 [-Out <dir>]
param([string]$Out = "$PSScriptRoot\..\out\cpp")
$ErrorActionPreference = 'Stop'
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = $null
if (Test-Path $vswhere) { $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath }
if (-not $vs) { $vs = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools" }
$vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$tests = @('ui_stage_test')
$lines = @('@echo off', ('call "{0}" >nul' -f $vcvars))
foreach ($t in $tests) {
    $lines += ('cl /nologo /EHsc /std:c++17 /W3 /Fo"{0}/" /Fe"{0}\{1}.exe" "{2}\{1}.cpp" || exit /b 1' -f $Out, $t, $PSScriptRoot)
    $lines += ('"{0}\{1}.exe" || exit /b 1' -f $Out, $t)
}
$bat = Join-Path $Out 'run_tmp.bat'
Set-Content -Encoding ASCII -Path $bat -Value $lines
cmd /c ('"{0}"' -f $bat)
$rc = $LASTEXITCODE
Remove-Item $bat -ErrorAction SilentlyContinue
exit $rc
