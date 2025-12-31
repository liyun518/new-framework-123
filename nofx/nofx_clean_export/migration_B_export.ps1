param(
  [switch]$SkipProjectZip
)

$ErrorActionPreference = "Stop"

# NOFX 方案B：导出 Docker 镜像（离线迁移）
# 用法：右键“以 PowerShell 运行” 或在 PowerShell 执行： .\migration_B_export.ps1

# 项目根目录（脚本所在目录）
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$BundleDir = Join-Path $Root "migration_bundle"
New-Item -ItemType Directory -Force -Path $BundleDir | Out-Null

$ImagesTar = Join-Path $BundleDir "nofx_images.tar"
$ProjectZip = Join-Path $BundleDir "nofx_project_without_data.zip"

Write-Host "[1/4] Checking docker compose status..."
docker compose ps | Out-Host

Write-Host "[2/4] Exporting images to: $ImagesTar"
# 镜像名来自 docker-compose 构建产物：nofx-nofx（后端）与 nofx-nofx-frontend（前端）
docker save -o $ImagesTar nofx-nofx nofx-nofx-frontend

if (-not $SkipProjectZip) {
  Write-Host "[3/4] Archiving minimal project (excluding data/.env/node_modules/.git) to: $ProjectZip"
  if (Test-Path $ProjectZip) { Remove-Item -Force $ProjectZip }

  # Stage only the minimal files/dirs required to run compose on another PC.
  $StageDir = Join-Path $BundleDir "_stage"
  if (Test-Path $StageDir) { Remove-Item -Recurse -Force $StageDir }
  New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

  $mustFiles = @(
    "docker-compose.yml",
    "Dockerfile.nofx-frontend",
    "frontend-server.mjs",
    "migration_B_import.ps1"
  )

  foreach ($f in $mustFiles) {
    $src = Join-Path $Root $f
    if (Test-Path $src) {
      Copy-Item -Force $src (Join-Path $StageDir $f)
    }
  }

  $mustDirs = @(
    "nofx-src",
    "NoFx_Package_周六022512_124315",
    "strategy-configs"
  )

  foreach ($d in $mustDirs) {
    $srcDir = Join-Path $Root $d
    if (!(Test-Path $srcDir)) { continue }
    $dstDir = Join-Path $StageDir $d
    New-Item -ItemType Directory -Force -Path $dstDir | Out-Null

    # Use robocopy for fast copying with exclusions.
    # /MIR: mirror, /XD: exclude dirs, /XF: exclude files
    $excludeDirs = @("data", "migration_bundle", ".git", "node_modules", "dist", "build", ".next", ".turbo")
    $excludeFiles = @(".env")

    $xdArgs = @()
    foreach ($x in $excludeDirs) { $xdArgs += @("/XD", $x) }
    $xfArgs = @()
    foreach ($x in $excludeFiles) { $xfArgs += @("/XF", $x) }

    # robocopy returns codes >= 8 as failure; 0-7 are ok.
    $rc = & robocopy $srcDir $dstDir /MIR /R:1 /W:1 @xdArgs @xfArgs
    $exitCode = $LASTEXITCODE
    if ($exitCode -ge 8) {
      throw "robocopy failed for $d with code $exitCode"
    }
  }

  Compress-Archive -Force -Path (Join-Path $StageDir "*") -DestinationPath $ProjectZip
  Remove-Item -Recurse -Force $StageDir
} else {
  Write-Host "[3/4] Skipping project zip as requested (-SkipProjectZip)"
}

Write-Host "[4/4] Writing README..."
$Readme = Join-Path $BundleDir "README_MIGRATION_B.md"
@"
# NOFX 方案B（离线迁移包）

本目录由 migration_B_export.ps1 自动生成。

## 包含内容
- nofx_images.tar：已构建好的 Docker 镜像（前端+后端），新机器可离线导入
- nofx_project_without_data.zip：项目源码（不含 data/ 与 .env），避免迁移账号数据
- migration_B_import.ps1：新机器一键导入与启动脚本

## 不包含（刻意不迁移）
- data/（包含 data.db：账号/交易所/策略/交易员等数据）
- .env（密钥/加密配置等）

如你想“账号不迁移”，请保持以上两项不要复制。
"@ | Set-Content -Encoding UTF8 $Readme

# Copy import script into bundle for convenience
$ImportScript = Join-Path $Root "migration_B_import.ps1"
if (Test-Path $ImportScript) {
  Copy-Item -Force $ImportScript (Join-Path $BundleDir "migration_B_import.ps1")
}

if (!(Test-Path $ImagesTar)) {
  throw "Image export failed: $ImagesTar not found"
}
if (-not $SkipProjectZip) {
  if (!(Test-Path $ProjectZip)) {
    throw "Project archive failed: $ProjectZip not found"
  }
}

Write-Host "Done. Copy the entire migration_bundle folder to the new PC."
Write-Host ("BundleDir: {0}" -f $BundleDir)
