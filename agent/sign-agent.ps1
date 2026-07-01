param(
    [string]$ExecutablePath = "dist\megamu-agent.exe",
    [string]$CertPath = $env:MEGAMU_CODE_SIGNING_PFX,
    [string]$CertPassword = $env:MEGAMU_CODE_SIGNING_PASSWORD,
    [string]$TimestampUrl = $env:MEGAMU_CODE_SIGNING_TIMESTAMP_URL
)

$ErrorActionPreference = "Stop"

if (-not $TimestampUrl) {
    $TimestampUrl = "http://timestamp.digicert.com"
}

if (-not (Test-Path -LiteralPath $ExecutablePath)) {
    throw "Executavel nao encontrado: $ExecutablePath"
}

if (-not $CertPath) {
    throw "Defina MEGAMU_CODE_SIGNING_PFX com o caminho do certificado PFX."
}

if (-not (Test-Path -LiteralPath $CertPath)) {
    throw "Certificado PFX nao encontrado: $CertPath"
}

$signtool = Get-Command signtool.exe -ErrorAction SilentlyContinue
if (-not $signtool) {
    $windowsKits = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
    if (Test-Path -LiteralPath $windowsKits) {
        $signtool = Get-ChildItem -Path $windowsKits -Recurse -Filter signtool.exe |
            Sort-Object FullName -Descending |
            Select-Object -First 1
    }
}

if (-not $signtool) {
    throw "signtool.exe nao encontrado. Instale Windows SDK ou adicione signtool.exe ao PATH."
}

$signArgs = @(
    "sign",
    "/fd", "SHA256",
    "/tr", $TimestampUrl,
    "/td", "SHA256",
    "/f", $CertPath
)

if ($CertPassword) {
    $signArgs += @("/p", $CertPassword)
}

$signArgs += $ExecutablePath

& $signtool.Source @signArgs
if ($LASTEXITCODE -ne 0) {
    throw "Falha ao assinar o executavel."
}

& $signtool.Source verify /pa /v $ExecutablePath
if ($LASTEXITCODE -ne 0) {
    throw "Assinatura nao passou na verificacao."
}

Write-Host "Executavel assinado e verificado: $ExecutablePath"
