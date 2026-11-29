param([switch]$Pointing)
$ErrorActionPreference = 'Stop'
try {
    $candidates = @(
        (Join-Path (Split-Path $PSScriptRoot -Parent) '.venv\Scripts\pythonw.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\pythonw.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe')
    )
    $command = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($command -and $command.Source -notmatch '\\WindowsApps\\') {
        $candidates += $command.Source
    }
    $python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $python) { throw 'Installer 64-bit Python og requirements.txt foerst.' }
    $project = Split-Path $PSScriptRoot -Parent
    # An existing instance owns the port and its own camera queue.
    $connection = Join-Path $project 'runtime\connection.json'
    if (Test-Path -LiteralPath $connection) {
        $saved = Get-Content -LiteralPath $connection -Raw | ConvertFrom-Json
        try {
            $null = Invoke-RestMethod -Uri ($saved.url + '/api/status') -Headers @{Authorization=('Bearer ' + $saved.token)} -TimeoutSec 2
            Write-Host 'Kontrolpanelet koerer allerede. Brug det aabne vindue eller astrocam_ctl.py.'
            exit 0
        } catch {}
    }
    $app = Join-Path $PSScriptRoot 'app.py'
    $runtime = Join-Path $project 'runtime'
    New-Item -ItemType Directory -Path $runtime -Force | Out-Null
    $temporary = Join-Path $runtime 'tmp'
    New-Item -ItemType Directory -Path $temporary -Force | Out-Null
    $env:TEMP = $temporary
    $env:TMP = $temporary
    $env:TMPDIR = $temporary
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $appArguments = @('"' + $app + '"')
    if ($Pointing) { $appArguments += '--pointing' }
    $process = Start-Process -FilePath $python -ArgumentList $appArguments -WorkingDirectory $project -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'console.log') -RedirectStandardError (Join-Path $runtime 'error.log')
    for ($attempt=0; $attempt -lt 12; $attempt++) {
        Start-Sleep -Milliseconds 500
        $process.Refresh()
        if ($process.HasExited) {
            $details = Get-Content -LiteralPath (Join-Path $runtime 'error.log') -Raw -ErrorAction SilentlyContinue
            throw "Kontrolpanelet kunne ikke starte. $details"
        }
        if (Test-Path -LiteralPath $connection) {
            $active = Get-Content -LiteralPath $connection -Raw | ConvertFrom-Json
            if ($active.pid -eq $process.Id) { exit 0 }
        }
    }
    throw 'Kontrolpanelet svarede ikke ved opstart. Se runtime\error.log.'
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
