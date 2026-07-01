# Atualiza os RVAs IL2CPP do build atual do MEGAMU e publica no backend.
# Faz tudo: instala deps, garante o Il2CppDumper, gera os RVAs e publica (--push).
# Normalmente chamado pelo atualizar-rvas.bat (duplo clique). Args extras sao
# repassados ao update_rvas.py (ex.: --dry-run, --game, --metadata).

# ── EDITE AQUI (opcional) ─────────────────────────────────────────────────────
# Caminho do seu Il2CppDumper.exe, se ele NAO estiver em Downloads/Desktop.
# Ex.: $DUMPER = "C:\Tools\Il2CppDumper\Il2CppDumper.exe"
$DUMPER = "$env:LOCALAPPDATA\Il2CppDumper\Il2CppDumper.exe"
# ──────────────────────────────────────────────────────────────────────────────

# Args extras (ex.: --dry-run, --game, --metadata) chegam em $args e sao repassados.
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot   # raiz agent/

function Fail($msg) { Write-Host "`nERRO: $msg" -ForegroundColor Red; exit 1 }

# 1) Python
$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { Fail "Python nao encontrado no PATH. Instale o Python 3 e tente de novo." }

# 2) Dependencias
Write-Host "Instalando dependencias..." -ForegroundColor Cyan
python -m pip install -r requirements.txt --quiet
if (-not $?) { Fail "Falha ao instalar dependencias (requirements.txt)." }

# 3) Resolver o Il2CppDumper.exe: caminho fixo -> env -> busca -> download
function Resolve-Dumper {
    if ($DUMPER -and (Test-Path $DUMPER)) { return (Resolve-Path $DUMPER).Path }
    if ($env:MEGAMU_IL2CPP_DUMPER -and (Test-Path $env:MEGAMU_IL2CPP_DUMPER)) {
        return (Resolve-Path $env:MEGAMU_IL2CPP_DUMPER).Path
    }
    $roots = @(
        (Join-Path $env:USERPROFILE "Downloads"),
        (Join-Path $env:USERPROFILE "Desktop"),
        $env:USERPROFILE,
        (Join-Path $PSScriptRoot "tools")
    ) | Where-Object { $_ -and (Test-Path $_) }
    foreach ($root in $roots) {
        $hit = Get-ChildItem -Path $root -Filter "Il2CppDumper.exe" -Recurse -ErrorAction SilentlyContinue |
               Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

$dumperExe = Resolve-Dumper
if (-not $dumperExe) {
    Write-Host "Il2CppDumper nao encontrado; tentando baixar o release mais recente..." -ForegroundColor Yellow
    try {
        $headers = @{ "User-Agent" = "MEGAMU-Agent" }
        $rel = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/Perfare/Il2CppDumper/releases/latest"
        $zips = @($rel.assets | Where-Object { $_.name -like "*.zip" })
        $asset = ($zips | Where-Object { $_.name -match "net47|net4" } | Select-Object -First 1)
        if (-not $asset) { $asset = $zips | Select-Object -First 1 }
        if (-not $asset) { throw "nenhum asset .zip no release" }

        $toolsDir = Join-Path $PSScriptRoot "tools\Il2CppDumper"
        New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
        $zipPath = Join-Path $toolsDir $asset.name
        Write-Host "Baixando $($asset.name)..." -ForegroundColor Cyan
        Invoke-WebRequest -Headers $headers -Uri $asset.browser_download_url -OutFile $zipPath
        Expand-Archive -Path $zipPath -DestinationPath $toolsDir -Force
        Remove-Item $zipPath -ErrorAction SilentlyContinue
        $hit = Get-ChildItem -Path $toolsDir -Filter "Il2CppDumper.exe" -Recurse -ErrorAction SilentlyContinue |
               Select-Object -First 1
        if ($hit) { $dumperExe = $hit.FullName }
    } catch {
        Write-Host "Falha ao baixar automaticamente: $_" -ForegroundColor Yellow
        Start-Process "https://github.com/Perfare/Il2CppDumper/releases"
        Fail "Baixe o Il2CppDumper, extraia em Downloads (ou defina `$DUMPER no topo deste arquivo) e rode de novo."
    }
}
if (-not $dumperExe) { Fail "Nao foi possivel obter o Il2CppDumper.exe." }
Write-Host "Il2CppDumper: $dumperExe" -ForegroundColor Green

# 4) Gerar + publicar
$argList = @("scripts/update_rvas.py", "--push", "--dumper", $dumperExe)
if ($args) { $argList += $args }
Write-Host "`nGerando e publicando RVAs..." -ForegroundColor Cyan
python @argList
$rc = $LASTEXITCODE

if ($rc -ne 0) { Fail "update_rvas.py terminou com codigo $rc. Veja as mensagens acima." }
Write-Host "`nConcluido. Abra o jogo e rode o agente (ou 'Inspecionar') para validar." -ForegroundColor Green
Write-Host "Se ainda travar em MLoginUI.Instance, os offsets de campo (offsets.py) tambem mudaram." -ForegroundColor DarkGray
exit 0
