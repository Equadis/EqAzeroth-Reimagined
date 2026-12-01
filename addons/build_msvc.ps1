# Builds EqUILayer.addon32 (32-bit, MSVC). usage: powershell -NoProfile -File addons/build_msvc.ps1 [-Out <dir>]
# MSVC matters here: ReShade's add-on classes use the MSVC C++ ABI, so every virtual call must be compiled by MSVC (EqUIGate's hand-made
# vtable call from a MinGW build is one of the suspected causes of its hang).
param([string]$Out = "$PSScriptRoot\bin")
$ErrorActionPreference = 'Stop'
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = $null
if (Test-Path $vswhere) { $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath }
if (-not $vs) { $vs = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools" }
$vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars32.bat'
if (-not (Test-Path $vcvars)) { throw "MSVC not found ($vcvars)" }
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$lines = @('@echo off', ('call "{0}" >nul' -f $vcvars),
    ('cl /nologo /LD /EHsc /std:c++17 /O2 /W3 /MT /D_CRT_SECURE_NO_WARNINGS /I"{1}\inc" /Fo"{0}/" /Fe"{0}\EqUILayer.addon32" "{1}\EqUILayer\EqUILayer.cpp" user32.lib' -f $Out, $PSScriptRoot))
$bat = Join-Path $Out 'build_tmp.bat'
Set-Content -Encoding ASCII -Path $bat -Value $lines
cmd /c ('"{0}"' -f $bat)
$rc = $LASTEXITCODE
Remove-Item $bat -ErrorAction SilentlyContinue
if ($rc -ne 0) { throw "cl failed ($rc)" }
Write-Host "built $Out\EqUILayer.addon32"
