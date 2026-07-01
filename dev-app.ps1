param(
    [ValidateSet("start", "stop", "restart", "status", "toggle")]
    [string]$Action = "toggle"
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$BackendPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$BackendUrl = "http://127.0.0.1:8000"
$FrontendUrl = "http://127.0.0.1:5173/dashboard"

function Write-Info {
    param([string]$Message)
    Write-Host "[MEGAMU DEV] $Message"
}

function Get-CimProcessById {
    param([int]$ProcessId)

    Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
}

function Get-PortProcesses {
    param([int]$Port)

    try {
        $connections = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
        $processIds = @($connections | Select-Object -ExpandProperty OwningProcess -Unique)

        foreach ($processId in $processIds) {
            Get-CimProcessById -ProcessId $processId
        }
    }
    catch {
        @()
    }
}

function Get-BackendProcesses {
    $allProcesses = @(Get-CimInstance Win32_Process)
    $commandMatches = @(
        $allProcesses | Where-Object {
            $commandLine = $_.CommandLine
            $commandLine -and (
                ($_.Name -like "python*.exe" -and $commandLine -like "*uvicorn*" -and $commandLine -like "*app.main:app*" -and $commandLine -like "*--port 8000*") -or
                ($_.Name -eq "cmd.exe" -and $commandLine -like "*MEGAMU Backend*" -and $commandLine -like "*app.main:app*")
            )
        }
    )
    $portMatches = @(
        Get-PortProcesses -Port 8000 | Where-Object {
            $_.CommandLine -and $_.CommandLine -like "*uvicorn*" -and $_.CommandLine -like "*app.main:app*"
        }
    )

    @($commandMatches + $portMatches) | Where-Object { $_ } | Sort-Object -Property ProcessId -Unique
}

function Get-FrontendProcesses {
    $allProcesses = @(Get-CimInstance Win32_Process)
    $commandMatches = @(
        $allProcesses | Where-Object {
            $commandLine = $_.CommandLine
            $commandLine -and (
                ($_.Name -eq "node.exe" -and $commandLine -like "*vite*" -and $commandLine -like "*--port 5173*") -or
                ($_.Name -eq "cmd.exe" -and $commandLine -like "*MEGAMU Frontend*" -and $commandLine -like "*npm.cmd run dev*")
            )
        }
    )
    $portMatches = @(
        Get-PortProcesses -Port 5173 | Where-Object {
            $_.CommandLine -and $_.CommandLine -like "*vite*"
        }
    )

    @($commandMatches + $portMatches) | Where-Object { $_ } | Sort-Object -Property ProcessId -Unique
}

function Stop-ProcessTree {
    param([int]$ProcessId)

    $children = @(Get-CimInstance Win32_Process | Where-Object { $_.ParentProcessId -eq $ProcessId })
    foreach ($child in $children) {
        Stop-ProcessTree -ProcessId $child.ProcessId
    }

    Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
}

function Stop-NamedProcesses {
    param(
        [string]$Label,
        [object[]]$Processes
    )

    $targets = @($Processes | Where-Object { $_ } | Sort-Object -Property ProcessId -Unique)
    if ($targets.Count -eq 0) {
        Write-Info "$Label ja esta parado."
        return
    }

    $ids = @($targets | ForEach-Object { $_.ProcessId }) -join ", "
    Write-Info "Encerrando $Label (PID $ids)..."

    foreach ($process in $targets) {
        Stop-ProcessTree -ProcessId $process.ProcessId
    }
}

function Ensure-BackendEnvironment {
    if (Test-Path $BackendPython) {
        return
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) {
        throw "Python nao encontrado no PATH. Instale o Python ou crie backend\.venv manualmente."
    }

    Write-Info "Criando ambiente Python em backend\.venv..."
    Push-Location $BackendDir
    try {
        & $python.Source -m venv .venv
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao criar o ambiente Python."
        }

        & $BackendPython -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao instalar as dependencias do backend."
        }
    }
    finally {
        Pop-Location
    }
}

function Ensure-FrontendEnvironment {
    if (Test-Path (Join-Path $FrontendDir "node_modules")) {
        return
    }

    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npm) {
        throw "npm.cmd nao encontrado no PATH. Instale o Node.js antes de iniciar o frontend."
    }

    Write-Info "Instalando dependencias do frontend..."
    Push-Location $FrontendDir
    try {
        & $npm.Source install
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao instalar as dependencias do frontend."
        }
    }
    finally {
        Pop-Location
    }
}

function Start-Backend {
    if (@(Get-BackendProcesses).Count -gt 0) {
        Write-Info "Backend ja esta rodando em $BackendUrl."
        return
    }

    Ensure-BackendEnvironment

    $command = "title MEGAMU Backend && cd /d `"$BackendDir`" && `"$BackendPython`" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
    Start-Process -FilePath "cmd.exe" -ArgumentList @("/k", $command) -WorkingDirectory $BackendDir
    Write-Info "Backend iniciado em $BackendUrl."
}

function Start-Frontend {
    if (@(Get-FrontendProcesses).Count -gt 0) {
        Write-Info "Frontend ja esta rodando em $FrontendUrl."
        return
    }

    Ensure-FrontendEnvironment

    $command = "title MEGAMU Frontend && cd /d `"$FrontendDir`" && npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort"
    Start-Process -FilePath "cmd.exe" -ArgumentList @("/k", $command) -WorkingDirectory $FrontendDir
    Write-Info "Frontend iniciado em $FrontendUrl."
}

function Start-DevApp {
    Start-Backend
    Start-Frontend
    Start-Sleep -Seconds 3
    Start-Process $FrontendUrl
    Write-Info "Pronto. Use $FrontendUrl para desenvolver."
}

function Stop-DevApp {
    Stop-NamedProcesses -Label "frontend" -Processes @(Get-FrontendProcesses)
    Stop-NamedProcesses -Label "backend" -Processes @(Get-BackendProcesses)
    Write-Info "Ambiente de desenvolvimento encerrado."
}

function Show-Status {
    $backend = @(Get-BackendProcesses)
    $frontend = @(Get-FrontendProcesses)

    if ($backend.Count -gt 0) {
        $backendIds = @($backend | ForEach-Object { $_.ProcessId }) -join ", "
        Write-Info "Backend: rodando em $BackendUrl (PID $backendIds)."
    }
    else {
        Write-Info "Backend: parado."
    }

    if ($frontend.Count -gt 0) {
        $frontendIds = @($frontend | ForEach-Object { $_.ProcessId }) -join ", "
        Write-Info "Frontend: rodando em $FrontendUrl (PID $frontendIds)."
    }
    else {
        Write-Info "Frontend: parado."
    }
}

switch ($Action.ToLowerInvariant()) {
    "start" {
        Start-DevApp
    }
    "stop" {
        Stop-DevApp
    }
    "restart" {
        Stop-DevApp
        Start-Sleep -Seconds 1
        Start-DevApp
    }
    "status" {
        Show-Status
    }
    "toggle" {
        if (@(Get-BackendProcesses).Count -gt 0 -or @(Get-FrontendProcesses).Count -gt 0) {
            Stop-DevApp
        }
        else {
            Start-DevApp
        }
    }
}
