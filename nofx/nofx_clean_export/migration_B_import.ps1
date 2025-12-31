$ErrorActionPreference = "Stop"

# NOFX 方案B：新机器离线导入 Docker 镜像并启动
# 用法：将 migration_bundle 拷贝到新机器后，在项目目录运行： .\migration_B_import.ps1

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$BundleDir = Join-Path $Root "migration_bundle"
$ImagesTar = Join-Path $BundleDir "nofx_images.tar"

if (!(Test-Path $ImagesTar)) {
  throw "找不到镜像包：$ImagesTar。请确认已把 migration_bundle 拷贝到本机。"
}

Write-Host "[1/4] 检查 Docker 是否可用..."
docker version | Out-Host

docker compose version | Out-Host

Write-Host "[2/4] 导入镜像：$ImagesTar"
docker load -i $ImagesTar

Write-Host "[3/4] 启动服务（如需重建可用 --build）"
# 账号不迁移：请确保项目目录下没有 data/ 和 .env（或至少不要放旧 data.db）
docker compose up -d

Write-Host "[4/4] 查看运行状态"
docker compose ps | Out-Host

Write-Host "完成。前端： http://localhost:3000  后端：http://localhost:8080"
