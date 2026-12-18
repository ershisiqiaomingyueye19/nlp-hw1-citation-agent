# 启动本地 GROBID（PDF 结构化解析服务），供 citation-agent 做精确引用定位。
#
# 用法（在仓库根目录执行）：
#   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -Check      # 只看环境是否就绪
#   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -WriteEnv   # 启动并写入 .env
#   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -Stop       # 停止容器
#
# 两种 Docker 位置都支持，自动探测：
#   1) Windows 侧的 Docker Desktop（docker 命令本机可用）；
#   2) WSL2 发行版里的 Docker Engine（本机实测走的是这条：Docker Desktop 4.103 在本机
#      起 WSL 引擎时报 "failed to create virtual disk: ... syntax is incorrect"，
#      于是改为在 Ubuntu-24.04 里装 docker.io，容器同样映射到 127.0.0.1:8070）。
#
# 说明：GROBID 官方只发布 Docker 镜像与源码包，单个 jar 没有主清单，不能 java -jar 直接跑。

param(
    [switch]$Check,
    [switch]$Stop,
    [switch]$WriteEnv,
    [switch]$KeepAlive,
    [int]$Port = 8070,
    [string]$Image = "lfoppiano/grobid:0.8.1",
    [string]$Distro = ""
)

$ErrorActionPreference = "Continue"
$repoRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $repoRoot ".env"
$url = "http://127.0.0.1:$Port"
$wslExe = Join-Path $env:SystemRoot "System32\wsl.exe"
$script:Mode = ""
$script:DockerExe = ""
$script:Distro = $Distro

function Get-WindowsDocker {
    $cmd = Get-Command docker -ErrorAction SilentlyContinue
    $cands = @()
    if ($cmd) { $cands += $cmd.Source }
    $cands += @(
        "C:\Program Files\Docker\Docker\resources\bin\docker.exe",
        "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe",
        "C:\Program Files\Docker\cli-bin\docker.exe"
    )
    foreach ($p in $cands) {
        if (-not (Test-Path $p)) { continue }
        # 注意：装过但没启动的 Docker Desktop 也会在 PATH 上，跑 version 会把
        # "failed to connect to the docker API ..." 写到 stderr；所以既看输出也看能不能连上，
        # 不能只凭"命令存在"就认定引擎可用。
        $out = (& $p version --format "{{.Server.Version}}" 2>&1 | Out-String)
        if ($out -match '(?m)^\s*\d+\.\d+') { return $p }
    }
    return ""
}

function Get-WslDistro {
    if ($script:Distro) { return $script:Distro }
    if (-not (Test-Path $wslExe)) { return "" }
    # 不用 `wsl -l -q` 的输出：wsl.exe 写的是 UTF-16，按控制台代码页解码会变成乱码，
    # 拿乱码名字再传给 -d 就是 WSL_E_DISTRO_NOT_FOUND。注册表里的 DistributionName 是干净的。
    $keys = Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction SilentlyContinue
    $names = @()
    foreach ($k in $keys) {
        $n = (Get-ItemProperty $k.PSPath -ErrorAction SilentlyContinue).DistributionName
        if ($n -and $n -ne "docker-desktop") { $names += $n }
    }
    if (-not $names) { return "" }
    $ubuntu = $names | Where-Object { $_ -match "Ubuntu" } | Select-Object -First 1
    if ($ubuntu) { return $ubuntu }
    return $names[0]
}

function Invoke-Docker {
    param([string[]]$DockerArgs)
    if ($script:Mode -eq "windows") { return (& $script:DockerExe @DockerArgs) }
    return (& $wslExe -d $script:Distro -u root -- docker @DockerArgs)
}

function Test-Alive {
    try {
        $r = Invoke-WebRequest -Uri "$url/api/isalive" -TimeoutSec 5 -UseBasicParsing
        return ($r.StatusCode -eq 200 -and $r.Content.Trim() -match "true")
    } catch {
        return $false
    }
}

# 走 WSL 时，发行版只要没有活动会话就会被回收，容器随之停掉；
# 用一个 sleep 占住会话，容器才能一直在。
function Ensure-Keeper {
    if ($script:Mode -ne "wsl") { return }
    $alive = (& $wslExe -d $script:Distro -u root -- pgrep -f "sleep 2147483" 2>$null)
    if ($alive) { return }
    Start-Process -FilePath $wslExe `
        -ArgumentList "-d", $script:Distro, "-u", "root", "--", "sleep", "2147483" `
        -WindowStyle Hidden | Out-Null
}

function Stop-Keeper {
    if ($script:Mode -ne "wsl") { return }
    & $wslExe -d $script:Distro -u root -- pkill -f "sleep 2147483" 2>$null | Out-Null
}

# ---- 探测运行位置 -----------------------------------------------------------
$winDocker = Get-WindowsDocker
if ($winDocker) {
    $script:Mode = "windows"
    $script:DockerExe = $winDocker
} else {
    $script:Distro = Get-WslDistro
    if ($script:Distro) {
        $v = (& $wslExe -d $script:Distro -u root -- docker version --format "{{.Server.Version}}" 2>$null)
        if (-not $v) {
            & $wslExe -d $script:Distro -u root -- systemctl start docker 2>$null | Out-Null
            Start-Sleep -Seconds 3
            $v = (& $wslExe -d $script:Distro -u root -- docker version --format "{{.Server.Version}}" 2>$null)
        }
        if ($v) { $script:Mode = "wsl" }
    }
}

if (-not $script:Mode) {
    Write-Host "[缺] 没找到可用的 Docker 引擎。" -ForegroundColor Yellow
    Write-Host "    两条路二选一：" -ForegroundColor Yellow
    Write-Host "    1) Docker Desktop 装好并启动（docker version 能出 Server 版本）" -ForegroundColor Yellow
    Write-Host "    2) WSL2 发行版里装 Docker Engine：wsl -d <发行版> -u root -- apt-get install -y docker.io" -ForegroundColor Yellow
    Write-Host "    没有 Docker 也能跑主程序：定位会退化为 approx_location（页码 + 字符区间），报告里会注明。" -ForegroundColor Yellow
    if ($Check -or $WriteEnv) { exit 1 }
    exit 0
}

$engineLabel = if ($script:Mode -eq "windows") { "Windows Docker（$script:DockerExe）" } else { "WSL:$script:Distro 里的 Docker" }

if ($Check) {
    Write-Host "[模式] $engineLabel"
    $ver = (& $wslExe -d $script:Distro -u root -- docker version --format "{{.Server.Version}}" 2>$null)
    if ($script:Mode -eq "windows") { $ver = & $script:DockerExe version --format "{{.Server.Version}}" 2>$null }
    Write-Host "[server] $ver"
    $ps = Invoke-Docker -DockerArgs @("ps", "--format", "{{.Names}} {{.Status}} {{.Ports}}")
    if ($ps) { Write-Host "[容器] $ps" } else { Write-Host "[容器] 无" }
    if (Test-Alive) { Write-Host "[grobid] 已在 $url 运行" -ForegroundColor Green }
    else { Write-Host "[grobid] 未运行，去掉 -Check 直接运行本脚本即可启动" -ForegroundColor Yellow }
    exit 0
}

if ($Stop) {
    Invoke-Docker -DockerArgs @("rm", "-f", "grobid") 2>$null | Out-Null
    Stop-Keeper
    Write-Host "[停止] 容器 grobid 已移除" -ForegroundColor Green
    exit 0
}

if (Test-Alive) {
    Write-Host "[跳过] $url 已有 GROBID 在跑" -ForegroundColor Green
} else {
    $existing = (Invoke-Docker -DockerArgs @("ps", "-a", "--filter", "name=^/grobid$", "--format", "{{.Names}}")) 2>$null
    if ($existing) {
        Invoke-Docker -DockerArgs @("start", "grobid") | Out-Null
    } else {
        Write-Host "[启动] $Image → 端口 $Port（首次需拉镜像，约 2 GB）"
        $ref = $Image
        $local = (Invoke-Docker -DockerArgs @("images", "--format", "{{.Repository}}:{{.Tag}}")) 2>$null
        if (-not ($local -contains $Image)) {
            # Docker Hub 在本机被 TLS 重置，镜像只能从能用的代理拉；拉到后打个本地 tag，
            # 这样配置里写的仍是官方镜像名，不把代理地址固化进任何文档。
            $proxy = "docker.1panel.live"
            Write-Host "[拉取] 直连不可用，改走 $proxy"
            Invoke-Docker -DockerArgs @("pull", "$proxy/$Image") | Out-Null
            Invoke-Docker -DockerArgs @("tag", "$proxy/$Image", $Image) | Out-Null
        }
        Invoke-Docker -DockerArgs @("run", "-d", "--name", "grobid", "--restart", "unless-stopped",
            "-p", "${Port}:8070", $ref) | Out-Null
    }
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 3
        if (Test-Alive) { $ready = $true; break }
    }
    if (-not $ready) {
        Write-Host "[失败] 180 秒内 /api/isalive 未返回 true，看日志：docker logs grobid" -ForegroundColor Red
        exit 1
    }
    Write-Host "[就绪] GROBID 在 $url" -ForegroundColor Green
}

if ($script:Mode -eq "wsl") {
    Ensure-Keeper
    Write-Host "[保活] WSL 里的容器需要发行版保持运行，已挂一个隐藏会话；关掉它用 -Stop" -ForegroundColor Cyan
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
    Write-Host "[注意] 配置优先级上 yaml 的 fulltext.grobid_url 会覆盖这个环境变量；" -ForegroundColor Yellow
    Write-Host "        真正生效的是 configs\chenlu.yaml 那一行，留空即视为不用 GROBID。" -ForegroundColor Yellow
} else {
    Write-Host "如需自动写进 .env，加 -WriteEnv；真正生效的是 configs\chenlu.yaml 的 fulltext.grobid_url" -ForegroundColor Cyan
}
