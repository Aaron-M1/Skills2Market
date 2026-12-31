<#
Sets up Skills2Market for this Windows user. No administrator rights needed. In this folder, run:

    powershell -ExecutionPolicy Bypass -File .\setup.ps1

It puts the Python packages in requirements.txt into a .venv folder here, from pypi.org, and adds two Start menu
shortcuts. It says so and asks before it does either. It never downloads anything else. Run it again after an
update, or if you move this folder.

  -Yes               don't ask first
  -ShortcutFolder    put the shortcuts somewhere other than the Start menu
#>
param(
    [switch]$Yes,
    [string]$ShortcutFolder = [Environment]::GetFolderPath('Programs')
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$venv = Join-Path $here '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
$requirements = Join-Path $here 'requirements.txt'
$env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'     # looking for Python must not install it

function Stop-Setup([string]$Message) {
    Write-Host ''
    Write-Host $Message -ForegroundColor Yellow
    exit 1
}

# Python from python.org or the Microsoft Store, 3.11 or newer, 64-bit. Returns its full path, or nothing.
function Find-Python {
    $test = "import sys, sysconfig; ok = sys.version_info >= (3, 11) and sysconfig.get_platform() in ('win-amd64', 'win-arm64'); print(sys.executable if ok else '')"
    $tries = @(@('py', '-3'), @('python'), @('python3'))
    $tries += @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:ProgramFiles\Python3*\python.exe" `
        -ErrorAction SilentlyContinue | ForEach-Object { , @($_.FullName) })
    foreach ($try in $tries) {
        $command = Get-Command $try[0] -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $command) { continue }
        $extra = @($try | Select-Object -Skip 1)
        try { $found = & $command.Source @extra -I -c $test 2>$null | Select-Object -Last 1 } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path -LiteralPath $found)) { return $found }
    }
}

function Test-GitBash {
    foreach ($key in 'HKCU:\SOFTWARE\GitForWindows', 'HKLM:\SOFTWARE\GitForWindows') {
        $path = (Get-ItemProperty $key -ErrorAction SilentlyContinue).InstallPath
        if ($path -and (Test-Path -LiteralPath (Join-Path $path 'bin\bash.exe'))) { return $true }
    }
    $git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    return [bool]($git -and (Test-Path -LiteralPath (Join-Path (Split-Path (Split-Path $git.Source)) 'bin\bash.exe')))
}

function Test-Program([string]$Name, [string[]]$Places) {
    if (Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue) { return $true }
    return [bool]($Places | Where-Object { Test-Path -LiteralPath $_ })
}

if (-not (Test-Path -LiteralPath $requirements)) {
    Stop-Setup 'requirements.txt is missing. Extract the whole zip file first, then run setup.ps1 from the extracted folder.'
}
$python = Find-Python
if (-not $python) {
    Stop-Setup ("Python 3.11 or newer (64-bit) is needed first.`n" +
        "Get it from https://www.python.org/downloads/windows/, then open a new PowerShell window and run this again.")
}

$packages = Get-Content -LiteralPath $requirements | ForEach-Object { ($_ -replace '#.*').Trim() } | Where-Object { $_ }
Write-Host 'Skills2Market setup'
Write-Host ''
Write-Host "Python found:  $python"
Write-Host ''
Write-Host 'This will:'
Write-Host "  1. Download these Python packages, and the ones they need, from pypi.org (about 250 MB once installed):"
$packages | ForEach-Object { Write-Host "       $_" }
Write-Host "     They go into $venv and nowhere else."
Write-Host "  2. Add two shortcuts, `"Skills2Market`" and `"Skills2Market demo`", to:"
Write-Host "       $ShortcutFolder"
Write-Host ''
if (-not $Yes) {
    $answer = Read-Host 'Go ahead? (y/n)'
    if ($answer -notmatch '^\s*y(es)?\s*$') { Stop-Setup 'Stopped. Nothing was installed.' }
}

# Keep an existing .venv only if its Python still runs and has the same version.
$version = 'import sys; print(sys.version_info[:2])'
$keep = $false
if (Test-Path -LiteralPath $venvPython) {
    try { $keep = (& $venvPython -I -c $version 2>$null) -eq (& $python -I -c $version) } catch { $keep = $false }
}
if (-not $keep) {
    Write-Host 'Preparing the .venv folder...'
    & $python -I -m venv --clear $venv
    if ($LASTEXITCODE -ne 0) { Stop-Setup 'Python could not make the .venv folder. Close Skills2Market if it is open, then run this again.' }
}

Write-Host 'Downloading the packages. This can take a few minutes...'
# --isolated ignores other package servers set on this PC. --only-binary means no package runs its own build script.
& $venvPython -I -m pip --isolated install --index-url https://pypi.org/simple --only-binary :all: `
    --disable-pip-version-check --quiet --requirement $requirements
if ($LASTEXITCODE -ne 0) {
    Stop-Setup 'The packages could not be installed. Check your internet connection, then run this again. The lines above say what went wrong.'
}

New-Item -ItemType Directory -Force -Path $ShortcutFolder | Out-Null
$shell = New-Object -ComObject WScript.Shell
foreach ($name in 'Skills2Market', 'Skills2Market demo') {
    $shortcut = $shell.CreateShortcut((Join-Path $ShortcutFolder "$name.lnk"))
    $shortcut.TargetPath = Join-Path $venv 'Scripts\pythonw.exe'
    $shortcut.Arguments = "`"$(Join-Path $here 'skills2market.pyw')`"" + $(if ($name -like '*demo') { ' --demo' })
    $shortcut.WorkingDirectory = $here
    $shortcut.Description = if ($name -like '*demo') { 'Try Skills2Market with made-up jobs' } else { 'Find internships and write a resume and letter for each' }
    $shortcut.Save()
}

Write-Host ''
Write-Host 'Done. Open "Skills2Market demo" from the Start menu to try it with made-up jobs.' -ForegroundColor Green
$local = $env:LOCALAPPDATA
$needed = @()
if (-not (Test-Program 'claude' @("$env:USERPROFILE\.local\bin\claude.exe"))) {
    $needed += 'Claude Code         https://code.claude.com/docs/en/setup'
}
if (-not (Test-GitBash)) {
    $needed += 'Git for Windows     https://git-scm.com/downloads/win'
}
if (-not (Test-Program 'pdflatex' @("$local\Programs\MiKTeX\miktex\bin\x64\pdflatex.exe", "$env:ProgramFiles\MiKTeX\miktex\bin\x64\pdflatex.exe"))) {
    $needed += 'MiKTeX              https://miktex.org/download'
}
if ($needed) {
    Write-Host ''
    Write-Host 'To make real documents you also need these. This script does not install them:'
    $needed | ForEach-Object { Write-Host "  $_" }
}
Write-Host ''
Write-Host 'The Check setup page in Skills2Market shows what is missing and how to get it.'
