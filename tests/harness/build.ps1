# Builds tests/harness/hlslrun.exe (D3D11 WARP compute runner) with whatever MSVC is installed.
# usage: powershell -NoProfile -File build.ps1 [-Out <dir>]
param([string]$Out = "$PSScriptRoot\bin")
$ErrorActionPreference = 'Stop'
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = $null
if (Test-Path $vswhere) { $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath }
if (-not $vs) { $vs = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools" }
$vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
if (-not (Test-Path $vcvars)) { throw "MSVC not found ($vcvars)" }
New-Item -ItemType Directory -Force $Out | Out-Null
$src = Join-Path $PSScriptRoot 'hlslrun.cpp'
$bat = Join-Path $Out 'build_tmp.bat'
$lines = @(
    '@echo off',
    ('call "{0}" >nul' -f $vcvars),
    ('cl /nologo /EHsc /O2 /W3 /Fo"{0}/" /Fe"{0}\hlslrun.exe" "{1}" d3d11.lib d3dcompiler.lib' -f $Out, $src)
)
Set-Content -Encoding ASCII -Path $bat -Value $lines
cmd /c ('"{0}"' -f $bat)
$rc = $LASTEXITCODE
Remove-Item $bat -ErrorAction SilentlyContinue
if ($rc -ne 0) { throw "cl failed ($rc)" }
Write-Host "built $Out\hlslrun.exe"
