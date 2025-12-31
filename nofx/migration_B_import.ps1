$ErrorActionPreference = "Stop"

## NOFX Migration - Option B
## Offline import Docker images and start services.

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

$TarName = "nofx_images.tar"
$CandidateDirs = @(
  $ScriptDir,
  (Join-Path $ScriptDir "migration_bundle")
)

$ImagesTar = $null
foreach ($dir in $CandidateDirs) {
  $candidate = Join-Path $dir $TarName
  if (Test-Path $candidate) {
    $ImagesTar = $candidate
    break
  }
}

if (-not $ImagesTar) {
  throw "Cannot find image bundle '$TarName'. Put it next to this script or in .\\migration_bundle\\$TarName"
}

Write-Host "[1/4] Checking Docker..."
docker version | Out-Host

docker compose version | Out-Host

Write-Host "[2/4] Importing images: $ImagesTar"
docker load -i $ImagesTar

Write-Host "[3/4] Starting services..."
docker compose up -d

Write-Host "[4/4] Service status"
docker compose ps | Out-Host

Write-Host "Done. Frontend: http://localhost:3000  Backend: http://localhost:8080"
