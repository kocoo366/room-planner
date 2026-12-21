# One-shot setup of the local room worker (home laptop, RTX 2060). Safe to run again (skips what is done).
# Run in PowerShell:
#   powershell -ExecutionPolicy Bypass -File C:\dev\room-planner\worker\setup_local.ps1
# or, before the repo exists:
#   irm https://raw.githubusercontent.com/kocoo366/room-planner/main/worker/setup_local.ps1 | iex
# Asks once for the Supabase URL and service key (typed by you, hidden, written only to worker\.env).
$ErrorActionPreference = 'Stop'
$Root = 'C:\dev\room-planner'
$HNet = 'C:\dev\_ext\HorizonNet'
$HNetCommit = '43b7fdea131e306f781a57b5476dd37390040fa5'

function Step($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User') }
function Pip-Retry([string[]]$pipArgs) {
    # big wheels (torch ~2.5 GB) can break on a shaky connection (SSL bad record mac) -> retry
    for ($i = 1; $i -le 4; $i++) {
        & $Py -m pip install --retries 10 --timeout 120 @pipArgs
        if ($LASTEXITCODE -eq 0) { return $true }
        Write-Warning "pip failed (try $i of 4), retrying in 10 s..."
        Start-Sleep -Seconds 10
    }
    return $false
}
function Cuda-Ok { try { return ((& $Py -c "import torch; print(torch.cuda.is_available())" 2>$null) -eq 'True') } catch { return $false } }
function Ensure-Tool($cmd, $wingetId) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Write-Host "$cmd not found -> installing $wingetId with winget (accept its prompts)"
        winget install -e --id $wingetId
        Refresh-Path
        if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { throw "$cmd still missing: open a new PowerShell and run this script again" }
    }
}

Step '1/7 Git, Python 3.12, NVIDIA driver'
Ensure-Tool git 'Git.Git'
function Has-Py312 { try { & py -3.12 --version *> $null; return ($LASTEXITCODE -eq 0) } catch { return $false } }
if (-not (Has-Py312)) { winget install -e --id Python.Python.3.12; Refresh-Path }
if (-not (Has-Py312)) { throw 'Python 3.12 missing: open a new PowerShell and run this script again' }
try { nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader } catch { Write-Warning 'nvidia-smi not found: install the NVIDIA driver, else the worker runs on CPU (slow depth check)' }

Step '2/7 Repository'
New-Item -ItemType Directory -Force C:\dev, C:\dev\_ext | Out-Null
if (Test-Path "$Root\.git") { git -C $Root pull -q } else { git clone -q https://github.com/kocoo366/room-planner.git $Root }
Set-Location $Root
$Py = "$Root\.venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { & py -3.12 -m venv .venv }
& $Py -m pip install -q --upgrade pip

Step '3/7 PyTorch with CUDA'
if (-not (Cuda-Ok)) {
    foreach ($idx in 'cu126', 'cu128', 'cu124') {
        [void](Pip-Retry @('torch', 'torchvision', '--index-url', "https://download.pytorch.org/whl/$idx"))
        if (Cuda-Ok) { break }
    }
}
if (-not (Cuda-Ok)) { throw 'PyTorch with CUDA could not be installed (see the pip messages above). Fix that first, then run this script again.' }
& $Py -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

Step '4/7 Worker packages + MoGe-2 (weights CC BY-NC-SA 4.0: non-commercial)'
if (-not (Pip-Retry @('-q', '-r', 'worker\requirements.txt', '-r', 'worker\requirements-local.txt'))) { throw 'package install failed: check the connection and run the script again' }
& $Py -m pip install -q --no-deps 'git+https://github.com/microsoft/MoGe.git' `
    'utils3d_moge @ git+https://github.com/EasternJournalist/utils3d-moge.git@62f09d58509485564e24d5d9f6aac9ee9ebc0c37' `
    'pipeline @ git+https://github.com/EasternJournalist/pipeline.git@1c511390d90226c00c101f34b84df26a0f8789b4'
& $Py -c "from moge.model.v2 import MoGeModel; print('MoGe ok')"

Step '5/7 HorizonNet'
if (-not (Test-Path "$HNet\.git")) { git clone -q https://github.com/sunset1995/HorizonNet.git $HNet }
git -C $HNet checkout -q $HNetCommit

Step '6/7 worker\.env (secret, gitignored)'
$envFile = "$Root\worker\.env"
$hasKey = (Test-Path $envFile) -and -not (Select-String -Path $envFile -Pattern 'PASTE' -Quiet)
if (-not $hasKey) {
    $url = Read-Host 'Supabase Project URL (https://....supabase.co)'
    $sec = Read-Host 'Supabase service_role key (hidden)' -AsSecureString
    $key = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    $lines = @("SUPABASE_URL=$url", "SUPABASE_SERVICE_KEY=$key", "HORIZONNET_DIR=$($HNet -replace '\\','/')", 'DEPTH_CHECK=1')
    [IO.File]::WriteAllLines($envFile, $lines)
    Remove-Variable key, sec
    Write-Host 'worker\.env written (not printed).'
} elseif (-not (Select-String -Path $envFile -Pattern '^DEPTH_CHECK=1' -Quiet)) {
    Add-Content $envFile 'DEPTH_CHECK=1'
}

Step '7/7 Start the room worker (Ctrl+C to stop; run this script again or the last line below to restart)'
Write-Host "Only ONE room worker should run: stop the office PC worker. Restart later with:`n  $Py $Root\worker\local_worker.py"
& $Py "$Root\worker\local_worker.py"
