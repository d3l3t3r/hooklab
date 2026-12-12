[CmdletBinding()]
param(
    [string]$PythonExe,
    [switch]$CheckOnly,
    [switch]$WhisperProbe,
    [string]$TorchIndex
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable a terminat cu codul $LASTEXITCODE." }
}

function Invoke-PythonCheck {
    param([string]$Code)
    $Code | & $PythonExe -X utf8 -
    if ($LASTEXITCODE -ne 0) { throw "Verificarea Python a eșuat." }
}

if (-not $PythonExe) {
    $environment = Join-Path $root '.gaming-venv'
    $PythonExe = Join-Path $environment 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
        if ($CheckOnly) { throw "Mediul Gaming lipsește. Rulează scriptul fără -CheckOnly sau indică -PythonExe." }
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        if ($launcher) { Invoke-Checked $launcher.Source @('-3.11', '-m', 'venv', $environment) }
        else { Invoke-Checked (Get-Command python).Source @('-m', 'venv', $environment) }
    }
}

Invoke-PythonCheck 'import sys; assert sys.version_info[:2] == (3, 11), "Use Python 3.11"; assert sys.prefix != sys.base_prefix, "Use a virtual environment"'
foreach ($tool in @('ffmpeg', 'ffprobe')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "$tool lipsește din PATH. Instalează FFmpeg cu ffprobe și redeschide PowerShell."
    }
    Invoke-Checked $tool @('-version') | Select-Object -First 1 | Write-Host
}
if (-not $CheckOnly) {
    if ($TorchIndex) {
        Invoke-Checked $PythonExe @('-m', 'pip', 'install', 'torch', 'torchaudio', '--index-url', $TorchIndex)
    }
    Invoke-Checked $PythonExe @('-m', 'pip', 'install', '-r', (Join-Path $root 'requirements.txt'))
}
Invoke-Checked $PythonExe @('-m', 'pip', 'check')
Invoke-PythonCheck 'import anthropic, av, ctranslate2, dotenv, fastapi, faster_whisper, huggingface_hub, librosa, numpy, python_multipart, soundfile, uvicorn; print("Importuri HookLab OK"); print("GPU CTranslate2:", ctranslate2.get_cuda_device_count())'

$dist = Join-Path $root 'web-app/dist'
$index = Join-Path $dist 'index.html'
if (-not (Test-Path -LiteralPath $index -PathType Leaf)) { throw 'Lipsește buildul web-app/dist. Verifică dacă pull-ul a adus ultimul main.' }
$assetUrls = [regex]::Matches([IO.File]::ReadAllText($index), '/web-app/assets/([^"''\s>]+)')
if ($assetUrls.Count -lt 2) { throw 'Buildul frontend nu are fișierele JavaScript și CSS așteptate.' }
foreach ($asset in $assetUrls) {
    if (-not (Test-Path -LiteralPath (Join-Path $dist "assets/$($asset.Groups[1].Value)") -PathType Leaf)) {
        throw "Lipsește din build: $($asset.Value)"
    }
}

if ($WhisperProbe) {
    Push-Location $root
    try {
        Invoke-PythonCheck 'from app import server, lyrics; import numpy as np; model=lyrics.load_model(); list(model.transcribe(np.zeros(16000,dtype=np.float32),language="en",vad_filter=False,beam_size=1)[0]); print("Inferenta Whisper OK:",model.model.device)'
    } finally { Pop-Location }
}

Write-Host "Frontend compilat OK. Pornește din $root cu:"
Write-Host ('  & "{0}" -m uvicorn app.server:app --port 8000' -f $PythonExe)
