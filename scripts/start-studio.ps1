<#
.SYNOPSIS
    AIVS 2.0 本地工作室一键启动脚本（FastAPI 后端 :8000 + Next.js 前端工作台 :3000）
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$apiDir = Join-Path $root "apps\api"
$webDir = Join-Path $root "apps\web"
$py = Join-Path $apiDir ".venv\Scripts\python.exe"
$alembic = Join-Path $apiDir ".venv\Scripts\alembic.exe"

Write-Host "[1/3] 校验数据库迁移至最新版本..." -ForegroundColor Cyan
Push-Location $apiDir
& $alembic upgrade head
Pop-Location

Write-Host "[2/3] 启动 FastAPI 制片引擎 (http://127.0.0.1:8000)..." -ForegroundColor Cyan
$apiProc = Start-Process -FilePath $py -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") -WorkingDirectory $apiDir -PassThru

Write-Host "[3/3] 启动 Next.js 暗黑工作室工作台 (http://127.0.0.1:3000)..." -ForegroundColor Cyan
$webProc = Start-Process -FilePath "npm.cmd" -ArgumentList @("run", "start") -WorkingDirectory $webDir -PassThru

Write-Host ""
Write-Host "AIVS 2.0 已就绪：" -ForegroundColor Green
Write-Host "  工作台地址 : http://127.0.0.1:3000" -ForegroundColor Yellow
Write-Host "  后端 API   : http://127.0.0.1:8000/docs" -ForegroundColor Yellow
Write-Host "按 Ctrl+C 退出时请手动关闭两个子窗口或按任意键停止服务。"

try {
    Wait-Process -Id $webProc.Id
} finally {
    if ($apiProc -and -not $apiProc.HasExited) { Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue }
    if ($webProc -and -not $webProc.HasExited) { Stop-Process -Id $webProc.Id -Force -ErrorAction SilentlyContinue }
}
