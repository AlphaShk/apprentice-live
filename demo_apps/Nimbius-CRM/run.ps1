# Creates a virtual environment on first use, installs the requirements and starts Nimbus CRM.
# Later starts need no internet connection.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$stamp = Join-Path $PSScriptRoot '.venv\requirements.installed'

if (-not (Test-Path $venvPython)) {
    $candidates = @('python', 'py', 'python3') + @(
        Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
            ForEach-Object { $_.FullName })
    $python = $null
    foreach ($candidate in $candidates) {
        if (-not (Get-Command $candidate -ErrorAction SilentlyContinue)) { continue }
        # Also filters out the Microsoft Store placeholder, which exits with an error.
        try { & $candidate -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>$null } catch { continue }
        if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
    }
    if (-not $python) {
        Write-Host 'Python 3.11 or newer was not found. Install it, open a new terminal and try again:'
        Write-Host '  winget install -e --id Python.Python.3.13 --scope user'
        exit 1
    }
    Write-Host 'Creating virtual environment...'
    & $python -m venv .venv
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

$wanted = (Get-FileHash requirements.txt).Hash
if (-not (Test-Path $stamp) -or (Get-Content $stamp) -ne $wanted) {
    Write-Host 'Installing requirements...'
    & $venvPython -m pip install --disable-pip-version-check -q -r requirements.txt
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Set-Content $stamp $wanted
}

& $venvPython server.py
exit $LASTEXITCODE
