# 启动本地 GROBID（PDF 结构化解析服务），供 citation-agent 做精确引用定位。
#
# 用法（在仓库根目录执行）：
#   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -Check      # 只看环境是否就绪
#   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -WriteEnv   # 启动并写入 .env
#   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -Stop       # 停止容器
#
# 说明：GROBID 官方只发布 Docker 镜像与源码包，单个 jar 没有主清单，不能 java -jar 直接跑；
# 因此本脚本要求本机有 Docker（Docker Desktop 或 WSL2 里的 Docker Engine）。

param(
    [switch]$Check,
    [switch]$Stop,
    [switch]$WriteEnv,
    [int]$Port = 8070,
    [string]$Image = "lfoppiano/grobid:0.8.1"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $repoRoot ".env"
$url = "http://127.0.0.1:$Port"

function Get-Docker {
    $cmd = Get-Command docker -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @(
            "C:\Program Files\Docker\Docker\resources\bin\docker.exe",
            "C:\Program Files\Docker\cli-bin\docker.exe"
        )) {
        if (Test-Path $p) { return $p }
    }
    return ""
}

function Test-Alive {
    try {
        $r = Invoke-WebRequest -Uri "$url/api/isalive" -TimeoutSec 5 -UseBasicParsing
        return ($r.StatusCode -eq 200 -and $r.Content.Trim() -match "true")
    } catch {
        return $false
    }
}

$docker = Get-Docker
if (-not $docker) {
    Write-Host "[缺] 没有找到 docker 命令。" -ForegroundColor Yellow
    Write-Host "    需要先装 Docker Desktop：https://www.docker.com/products/docker-desktop/" -ForegroundColor Yellow
    Write-Host "    装完重启，确认 docker version 能输出 Server 版本，再重跑本脚本。" -ForegroundColor Yellow
    Write-Host "    没有 Docker 也能跑主程序：引用定位会退化为 approx_location（页码 + 字符区间），报告里会注明。" -ForegroundColor Yellow
    if ($Check -or $WriteEnv) { exit 1 }
    exit 0
}

if ($Check) {
    Write-Host "[docker] $docker"
    try {
        $ver = & $docker version --format "{{.Server.Version}}" 2>$null
        Write-Host "[server] $ver"
    } catch {
        Write-Host "[server] 未运行（Docker Desktop 没启动？）" -ForegroundColor Yellow
    }
    if (Test-Alive) { Write-Host "[grobid] 已在 $url 运行" -ForegroundColor Green }
    else { Write-Host "[grobid] 未运行，可用 -WriteEnv 启动" -ForegroundColor Yellow }
    exit 0
}

if ($Stop) {
    & $docker stop grobid 2>$null | Out-Null
    & $docker rm grobid 2>$null | Out-Null
    Write-Host "[停止] 容器 grobid 已移除" -ForegroundColor Green
    exit 0
}

if (Test-Alive) {
    Write-Host "[跳过] $url 已有 GROBID 在跑" -ForegroundColor Green
} else {
    $existing = (& $docker ps -a --filter "name=^/grobid$" --format "{{.Names}}") 2>$null
    if ($existing) {
        & $docker start grobid | Out-Null
    } else {
        Write-Host "[拉取/启动] $Image → 端口 $Port（首次约 1–2 分钟）"
        & $docker run -d --name grobid -p "${Port}:8070" $Image | Out-Null
    }
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 3
        if (Test-Alive) { $ready = $true; break }
    }
    if (-not $ready) {
        Write-Host "[失败] 90 秒内 /api/isalive 未返回 true，看日志：docker logs grobid" -ForegroundColor Red
        exit 1
    }
    Write-Host "[就绪] GROBID 在 $url" -ForegroundColor Green
}

if ($WriteEnv) {
    $lines = @()
    if (Test-Path $envPath) { $lines = Get-Content $envPath -Encoding UTF8 }
    $found = $false
    $lines = $lines | ForEach-Object {
        if ($_ -match "^\s*GROBID_URL\s*=") { $found = $true; "GROBID_URL=$url" } else { $_ }
    }
    if (-not $found) { $lines += "GROBID_URL=$url" }
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($envPath, $lines, $utf8)
    Write-Host "[写入] .env 的 GROBID_URL=$url（重启启动台后生效）" -ForegroundColor Green
} else {
    Write-Host "如需自动写进 .env，加 -WriteEnv；或手工填 GROBID_URL=$url" -ForegroundColor Cyan
}