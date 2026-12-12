# terminator - the command for the whole harness (Claude Code or Copilot edition, Windows PowerShell 5.1 or 7).
#
#   .\terminator.cmd install     once: adds a `terminator` command to your PowerShell profile
#                                (the .cmd works even when PowerShell blocks downloaded scripts)
#   terminator                   home screen: checks and the next command to run
#   terminator --help            all commands
#
# Before Python starts: runs your setPip and setUv aliases if you have them, then picks the Python:
# $env:PYTHON if set, else the uv project environment (pyproject.toml + uv), else python, else py -3.
$ErrorActionPreference = "Continue"

if ($args.Count -gt 0 -and $args[0] -eq "install") {
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    Get-ChildItem -Path $here -Recurse -File -Include *.ps1, *.cmd, *.py -ErrorAction SilentlyContinue | Unblock-File
    $function = 'function terminator { $r = git rev-parse --show-toplevel 2>$null; $s = if ($r) { Join-Path $r "terminator.ps1" }; ' +
                'if ($s -and (Test-Path $s)) { & $s @args } else { Write-Host "terminator: run it inside a repository that has the harness." } }'
    if (-not (Test-Path $PROFILE)) { New-Item -ItemType File -Force -Path $PROFILE | Out-Null }
    if (Select-String -Path $PROFILE -Pattern "function terminator" -Quiet) {
        Write-Host "terminator is already in your profile: $PROFILE"
    } else {
        Add-Content -Path $PROFILE -Value "`r`n# terminator (agent optimizer)`r`n$function"
        Write-Host "Added the terminator command to $PROFILE"
    }
    $policy = Get-ExecutionPolicy -Scope CurrentUser
    if ($policy -in @("Restricted", "AllSigned", "Undefined") -and (Get-ExecutionPolicy) -in @("Restricted", "AllSigned")) {
        Write-Host "Your PowerShell does not run profile scripts. Allow your own scripts once with:"
        Write-Host "  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned"
    }
    Write-Host "Open a new PowerShell window, go to your repository, and type: terminator"
    exit 0
}

# Repository root: the git repository you are in, else the folder of this script.
$root = git rev-parse --show-toplevel 2>$null
if (-not $root -or -not (Test-Path (Join-Path $root ".optimizer/scripts/cli.py"))) {
    $root = Split-Path -Parent $MyInvocation.MyCommand.Path
}
if (-not (Test-Path (Join-Path $root ".optimizer/scripts/cli.py"))) {
    Write-Host "terminator: run it inside a repository that has the harness (.optimizer\ at its root)."
    exit 1
}
Set-Location $root

foreach ($name in @("setPip", "setUv")) {  # company settings for pip and uv, when you have them
    if (Get-Command $name -ErrorAction SilentlyContinue) { & $name | Out-Null }
}

function Find-Python {
    if ($env:PYTHON -and (Test-Path $env:PYTHON)) { return $env:PYTHON }
    if ((Test-Path "pyproject.toml") -and (Get-Command uv -ErrorAction SilentlyContinue)) {
        $p = uv run python -c "import sys; print(sys.executable)" 2>$null | Select-Object -Last 1
        if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $p = python -c "import sys; print(sys.executable)" 2>$null | Select-Object -Last 1
        if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() }   # the Microsoft Store stub prints nothing
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $p = py -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -Last 1
        if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host "Python 3.10+ not found. Install it from python.org (tick 'Add python.exe to PATH'), or set `$env:PYTHON."
    exit 1
}

& $python -c "import yaml, mlflow, rich, questionary" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "The harness needs pyyaml, mlflow, rich and questionary for $python"
    $answer = Read-Host "Install them now? [Y/n]"
    if ($answer -notmatch "^[nN]") {
        if ((Test-Path "pyproject.toml") -and (Get-Command uv -ErrorAction SilentlyContinue)) { uv add pyyaml mlflow rich questionary }
        else { & $python -m pip install pyyaml mlflow rich questionary }
    }
    & $python -c "import yaml, mlflow, rich, questionary" 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Host "Still missing. Install them, then run terminator again."; exit 1 }
}

# Start-Process keeps the console attached: the live view draws and the review questions take your answers.
$quoted = foreach ($a in @(".optimizer/scripts/cli.py") + $args) { if ("$a" -match '[\s"]') { '"' + ("$a" -replace '"', '\"') + '"' } else { "$a" } }
$process = Start-Process -FilePath $python -ArgumentList $quoted -NoNewWindow -Wait -PassThru
exit $process.ExitCode
