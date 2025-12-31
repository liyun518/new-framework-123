param(
  [string]$OutDir = "nofx_clean_export"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Target = Join-Path $Root $OutDir
if (Test-Path $Target) {
  Write-Host "Removing existing output dir: $Target"
  Remove-Item -Recurse -Force $Target
}
New-Item -ItemType Directory -Force -Path $Target | Out-Null

Write-Host "Creating clean export at: $Target"

$mustFiles = @(
  "docker-compose.yml",
  "Dockerfile.nofx-frontend",
  "frontend-server.mjs",
  "migration_B_export.ps1",
  "migration_B_import.ps1"
)

foreach ($f in $mustFiles) {
  $src = Join-Path $Root $f
  if (Test-Path $src) {
    Copy-Item -Force $src (Join-Path $Target $f)
  } else {
    Write-Host "WARN: missing file: $f"
  }
}

$mustDirs = @(
  "nofx-src",
  "NoFx_Package_周六022512_124315",
  "strategy-configs"
)

$excludeDirs = @(
  "data",
  "migration_bundle",
  $OutDir,
  ".git",
  "node_modules",
  "dist",
  "build",
  ".next",
  ".turbo",
  ".cache",
  ".idea",
  ".vscode"
)

$excludeFiles = @(
  ".env",
  "*.log",
  "*.tmp"
)

foreach ($d in $mustDirs) {
  $srcDir = Join-Path $Root $d
  if (!(Test-Path $srcDir)) {
    Write-Host "WARN: missing dir: $d"
    continue
  }
  $dstDir = Join-Path $Target $d
  New-Item -ItemType Directory -Force -Path $dstDir | Out-Null

  $xdArgs = @()
  foreach ($x in $excludeDirs) { $xdArgs += @("/XD", $x) }
  $xfArgs = @()
  foreach ($x in $excludeFiles) { $xfArgs += @("/XF", $x) }

  Write-Host "Copying $d ..."
  & robocopy $srcDir $dstDir /MIR /R:1 /W:1 @xdArgs @xfArgs | Out-Null
  $exitCode = $LASTEXITCODE
  if ($exitCode -ge 8) {
    throw "robocopy failed for $d with code $exitCode"
  }
}

Write-Host "Done. Clean directory ready: $Target"
Write-Host "You can zip it or move it to another PC."
