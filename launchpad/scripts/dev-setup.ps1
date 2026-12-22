# local-ai-launchpad dev setup for Windows (PowerShell 5.1+ or PowerShell 7).
#
#   1. sets up the project's own Python 3.14 (uv, under <project>\.python) and <project>\.venv; the same
#      bootstrap every launcher runs, and it never uses a Python from the system
#   2. installs the developer packages (requirements.txt: pytest, coverage) in .venv; a normal start does not
#   3. detects llama.cpp, Ollama and LM Studio
#   4. audits the project's imports against requirements.in
#   5. writes everything it found to <project>\config\.system.env
#
# Usage:  launchpad\scripts\dev-setup.ps1 [-Fix] [-Recreate]
#   -Fix          append third-party imports missing from requirements.in
#   -Recreate     delete and rebuild .venv

[CmdletBinding()]
param([switch]$Fix, [switch]$Recreate)

$ErrorActionPreference = 'Stop'
$RootDir  = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$VenvDir  = Join-Path $RootDir '.venv'
$VenvPy   = Join-Path $VenvDir 'Scripts\python.exe'
$ReqFile  = Join-Path $RootDir 'launchpad\requirements.in'
$LockFile = Join-Path $RootDir 'launchpad\requirements.txt'
$ConfigDir = Join-Path $RootDir 'config'
[void][System.IO.Directory]::CreateDirectory($ConfigDir)
$EnvFile  = Join-Path $ConfigDir '.system.env'

try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}

# --- Look & feel (glyphs built from code points so the file stays pure ASCII) -------------------
$Tick = [string][char]0x2714; $Cross = [string][char]0x2718; $Dot = [string][char]0x25CF
$Arrow = [string][char]0x276F; $H = [string][char]0x2500
function Step([string]$t) { Write-Host ''; Write-Host "  $Arrow " -ForegroundColor Magenta -NoNewline; Write-Host $t -ForegroundColor White }
function Ok([string]$k, [string]$v)   { Write-Host "    $Tick " -ForegroundColor Green -NoNewline;  Write-Host ($k.PadRight(11)) -NoNewline; Write-Host $v -ForegroundColor DarkGray }
function Miss([string]$k, [string]$v) { Write-Host "    $Dot " -ForegroundColor DarkYellow -NoNewline; Write-Host ($k.PadRight(11)) -NoNewline; Write-Host $v -ForegroundColor DarkGray }
function Fail([string]$m) { Write-Host "    $Cross $m" -ForegroundColor Red }

Write-Host ''
Write-Host "  $H$H$H  local-ai-launchpad  $Dot  dev setup  $H$H$H" -ForegroundColor Cyan
Write-Host "  $RootDir" -ForegroundColor DarkGray

# Run a native command, merge stderr into stdout (llama-server prints --version on stderr), never throw.
function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { return (& $Exe @Arguments 2>&1 | ForEach-Object { "$_" }) } catch { return @() } finally { $ErrorActionPreference = $prev }
}
function First-Line($lines) { ($lines | Where-Object { $_ -and $_.Trim() } | Select-Object -First 1) }

# --- 1. Python and .venv: the project's own, set up by the bootstrap every launcher calls --------------------------
# It never uses a Python found on the system: uv installs 3.14 under <project>\.python, and .venv is built from it
# (scripts\lib\bootstrap.bat; it needs uv on the PATH and says so when it is not).
Step 'Python and .venv'
if ($Recreate -and (Test-Path $VenvDir)) { Remove-Item -Recurse -Force $VenvDir; Miss 'removed' $VenvDir }
& (Join-Path $RootDir 'launchpad\scripts\lib\bootstrap.bat')
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPy)) { Fail 'Could not set up the Python of this project (see above).'; exit 1 }
$SysPy = $VenvPy
$SysPyVer = [version](((First-Line (Invoke-Native $VenvPy @('--version'))) -replace '^Python ', '').Trim())
$pythons = @{}
$pythons[$SysPy] = $SysPyVer
Ok 'python' "$SysPy  (Python $SysPyVer)"

# --- 2. Developer packages: the command in launchpad\tests\README.md ("Coverage"), with full paths ------------------
Step 'Developer packages'
& uv pip install --python $VenvDir --require-hashes -r $LockFile
if ($LASTEXITCODE -ne 0) { Fail 'Could not install the developer packages (see above).'; exit 1 }
Ok 'installed' $LockFile

# --- 3. Local AI runtimes -------------------------------------------------------------------------
Step 'Local runtimes'
function Find-Exe([string]$name, [string[]]$extra) {
    $c = Get-Command $name -ErrorAction SilentlyContinue | Where-Object CommandType -eq 'Application' | Select-Object -First 1
    if ($c) { return $c.Source }
    foreach ($p in $extra) { if ($p -and (Test-Path -LiteralPath $p)) { return $p } }
    return $null
}
$LlamaServer = if ($env:LLAMA_SERVER -and (Test-Path -LiteralPath $env:LLAMA_SERVER)) { $env:LLAMA_SERVER } else {
    Find-Exe 'llama-server' @((Join-Path $RootDir 'bin\llama-server.exe')) }
$LlamaVer = $null
if ($LlamaServer) { $LlamaVer = (First-Line (Invoke-Native $LlamaServer @('--version') | Where-Object { $_ -match '^version:' })) -replace '^version:\s*', '' }
if ($LlamaServer) { Ok 'llama.cpp' "$LlamaServer  $LlamaVer" } else { Miss 'llama.cpp' 'not found   (winget install llama.cpp)' }

$Ollama = Find-Exe 'ollama' @((Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'))
$OllamaVer = $null
if ($Ollama) {
    $m = [regex]::Match(((Invoke-Native $Ollama @('--version')) -join ' '), 'version is (\d+\.\d+\.\d+\S*)')
    if ($m.Success) { $OllamaVer = $m.Groups[1].Value }
}
if ($Ollama) { Ok 'Ollama' "$Ollama  $OllamaVer" } else { Miss 'Ollama' 'not found   (winget install Ollama.Ollama)' }

$LmsCli = Find-Exe 'lms' @((Join-Path $env:USERPROFILE '.lmstudio\bin\lms.exe'))
$LmApp  = Find-Exe 'LM Studio' @((Join-Path $env:LOCALAPPDATA 'Programs\LM Studio\LM Studio.exe'), (Join-Path $env:ProgramFiles 'LM Studio\LM Studio.exe'))
if (-not $LmApp) {   # fall back to the per-user uninstall entry
    $reg = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
           Where-Object { $_.DisplayName -like 'LM Studio*' } | Select-Object -First 1
    if ($reg -and $reg.InstallLocation) { $cand = Join-Path $reg.InstallLocation 'LM Studio.exe'; if (Test-Path $cand) { $LmApp = $cand } }
}
$LmFound = [bool]($LmApp -or $LmsCli)
if ($LmFound) { Ok 'LM Studio' ((@($LmApp, $LmsCli) | Where-Object { $_ }) -join '  +  ') } else { Miss 'LM Studio' 'not found   (winget install ElementLabs.LMStudio)' }

# --- Hardware report (detection lives in utils\hardware.py) -------------------------------------
Step 'Hardware'
$HwFile = Join-Path $ConfigDir '.hardware.env'
$hwOut  = Invoke-Native $VenvPy @((Join-Path $RootDir 'launchpad\utils\hardware.py'), '--out', $HwFile)
if ($LASTEXITCODE -eq 0 -and (Test-Path $HwFile)) {
    $hw = @{}
    foreach ($l in (Get-Content $HwFile)) { if ($l -match '^(HW_\w+)="(.*)"$') { $hw[$Matches[1]] = $Matches[2] } }
    Ok 'CPU'    "$($hw.HW_CPU_NAME)  ($($hw.HW_CPU_THREADS) threads)"
    Ok 'RAM'    ("{0:N1} GB" -f ([int]$hw.HW_RAM_MB / 1024))
    if ($hw.HW_GPU_KIND -eq 'none') { Miss 'GPU' 'none detected (CPU mode)' }
    else { Ok 'GPU' "$($hw.HW_GPU_NAME)  $([math]::Round([int]$hw.HW_VRAM_MB / 1024)) GB VRAM  -> $($hw.HW_RECOMMENDED_MODE) mode" }
    if ($hw.HW_GPU_KIND -ne 'none' -and $hw.HW_GPU_USABLE_BY_LLAMACPP -ne 'true') { Miss 'note' 'your llama.cpp build does not use this GPU (CPU-only build?)' }
    Ok 'written' $HwFile
} else {
    $hwOut | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
    Fail 'Hardware detection failed (could not read RAM)'
}

# --- 4. Dependency audit --------------------------------------------------------------------------
Step 'Dependencies'
$audit = @'
import ast, importlib.metadata as md, json, re, sys
from pathlib import Path
root = Path(sys.argv[1])
app = root / "launchpad"
TOOLING = {"pytest", "coverage"}          # coverage: tests/run.py --cov; pytest: for people who use it from an IDE
dirs = [d for d in ("scripts", "tests", "tools", "utils") if (app / d).is_dir()]
files = [f for d in dirs for f in (app / d).rglob("*.py")]
local = {f.stem for f in files} | {p.name for d in dirs for p in (app / d).iterdir() if p.is_dir()}
local |= {f.stem for f in (app / "engines").rglob("*.py")}     # own modules the tests import
dists = md.packages_distributions()
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()
def names(req):
    return {norm(m.group()) for l in (req.read_text(encoding="utf-8").splitlines() if req.exists() else [])
            if (m := re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", l.strip()))}
# An engine's packages go into its own environment. Only a test may name one here (it runs against a fake).
engine = {n for req in (app / "engines").glob("*/requirements.in") for n in names(req)}
used = set()
for f in files:
    own_env = engine if f.is_relative_to(app / "tests") else set()
    for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
               [n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else []
        for m in mods:
            top = m.split(".")[0]
            if top not in sys.stdlib_module_names and top not in local:
                used |= {norm(dists[top][0] if top in dists else top)} - own_env
used |= TOOLING
declared = names(app / "requirements.in")
print(json.dumps({"used": sorted(used), "declared": sorted(declared), "missing": sorted(used - declared)}))
'@
$result = $null
$json = ($audit | & $VenvPy - $RootDir) -join ''
try { $result = $json | ConvertFrom-Json } catch { Fail "Dependency audit failed: $json"; exit 1 }
Ok 'required' ((@($result.used) -join ', '))
Ok 'declared' ((@($result.declared) -join ', '))
$missing = @($result.missing)
if ($missing.Count -eq 0) {
    Ok 'status' 'every required package is in requirements.in'
} elseif ($Fix) {
    $add = ($missing | ForEach-Object { "$_" }) -join [Environment]::NewLine
    [IO.File]::AppendAllText($ReqFile, $add + [Environment]::NewLine)
    Ok 'fixed' "appended to requirements.in: $($missing -join ', ')  (then lock it: uv pip compile --universal --python-version 3.14 --generate-hashes requirements.in -o requirements.txt, in launchpad\)"
} else {
    Miss 'MISSING' "$($missing -join ', ')   -> re-run with -Fix to append"
}

# --- 5. .system.env -------------------------------------------------------------------------------
Step '.system.env'
function Q($v) { if ($null -eq $v) { '""' } else { '"' + ("$v" -replace '"', '\"') + '"' } }
function YN([bool]$b) { if ($b) { 'true' } else { 'false' } }
$lines = @(
    '# Generated by launchpad\scripts\dev-setup.ps1 - do not edit, do not commit.'
    "GENERATED_AT=$(Q ([DateTime]::UtcNow.ToString('o')))"
    "OS=$(Q ((Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue).Caption))"
    "OS_BUILD=$(Q ([Environment]::OSVersion.Version))"
    "POWERSHELL=$(Q $PSVersionTable.PSVersion)"
    "PROJECT_ROOT=$(Q $RootDir)"
    ''
    "PYTHON_SYSTEM=$(Q $SysPy)"
    "PYTHON_SYSTEM_VERSION=$(Q $SysPyVer)"
    "PYTHON_ALL=$(Q (($pythons.GetEnumerator() | Sort-Object Value -Descending | ForEach-Object { "$($_.Value)=$($_.Key)" }) -join ';'))"
    "VENV_PATH=$(Q $VenvDir)"
    "VENV_PYTHON=$(Q $VenvPy)"
    "VENV_PYTHON_VERSION=$(Q ((First-Line (Invoke-Native $VenvPy @('--version'))) -replace '^Python ', ''))"
    ''
    "LLAMACPP_INSTALLED=$(YN ([bool]$LlamaServer))"
    "LLAMACPP_SERVER=$(Q $LlamaServer)"
    "LLAMACPP_VERSION=$(Q $LlamaVer)"
    "OLLAMA_INSTALLED=$(YN ([bool]$Ollama))"
    "OLLAMA_PATH=$(Q $Ollama)"
    "OLLAMA_VERSION=$(Q $OllamaVer)"
    "LMSTUDIO_INSTALLED=$(YN $LmFound)"
    "LMSTUDIO_APP=$(Q $LmApp)"
    "LMSTUDIO_CLI=$(Q $LmsCli)"
    ''
    "REQUIRED_PACKAGES=$(Q (@($result.used) -join ','))"
    "MISSING_FROM_REQUIREMENTS=$(Q ($missing -join ','))"
)
[IO.File]::WriteAllText($EnvFile, ($lines -join [Environment]::NewLine) + [Environment]::NewLine, (New-Object Text.UTF8Encoding($false)))
Ok 'written' $EnvFile

# --- Next steps, in plain language ----------------------------------------------------------------
function Hint([string]$text, [string]$cmd) {
    Write-Host "    $text" -ForegroundColor Gray
    if ($cmd) { Write-Host "        $cmd" -ForegroundColor Yellow }
}
$stillMissing = $missing.Count -gt 0 -and -not $Fix
Write-Host ''
if ($stillMissing) { Write-Host "  $Dot almost ready - one thing left" -ForegroundColor DarkYellow }
else               { Write-Host "  $Tick ready" -ForegroundColor Green }
Write-Host ''
Write-Host "  What to do next" -ForegroundColor White
$n = 1
if ($stillMissing) {
    Hint "$n. Your code uses packages that are not listed in launchpad\requirements.in. Add them with:" "launchpad\scripts\dev-setup.ps1 -Fix"
    Hint "   (or install them by hand, in the project folder:  uv pip install --python .venv $($missing -join ' '))" $null
    $n++
}
Hint "$n. Turn on the project's Python environment in this terminal (do this once per terminal window):" ".\.venv\Scripts\Activate.ps1"
Hint "   You will see (.venv) at the start of your prompt. If Windows blocks it, run this once, then try again:" "Set-ExecutionPolicy -Scope CurrentUser RemoteSigned"
$n++
Hint "$n. Install a Python package into the project (in the project folder; .venv has no pip of its own):" "uv pip install --python .venv <package-name>"
Hint "   Then record it so others get it too: add a line with its name to launchpad\requirements.in, then make requirements.txt from it with uv pip compile --generate-hashes." $null
$n++
Hint "$n. Re-install everything listed in requirements.txt at any time:" "uv pip install --python .venv --require-hashes -r launchpad/requirements.txt"
$n++
Hint "$n. Run the tests:" ".venv\Scripts\python.exe launchpad\tests\run.py"
if (-not $LlamaServer) { $n++; Hint "$n. llama.cpp is missing. Install it, then open a NEW terminal and run this script again:" "winget install llama.cpp" }
Write-Host ''
if ($stillMissing) { exit 2 }
