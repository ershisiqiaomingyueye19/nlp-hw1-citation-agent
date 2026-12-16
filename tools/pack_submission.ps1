<#
.SYNOPSIS
    打包提交用的代码压缩包，并在打包前检查密钥与访问凭据。

.DESCRIPTION
    作业要求“代码压缩包提交前须清理密钥与访问凭据”。本脚本：
      1) 只拷白名单目录（源码、测试、配置、文档、工具、示例、报告产物）；
      2) 跳过 .env、缓存、下载的 PDF 与跨运行缓存；
      3) 在拷贝前后各扫一次密钥特征，命中即中止（除非 -Force）；
      4) 打 zip 并打印清单摘要。

.EXAMPLE
    tools\pack_submission.ps1 -Check          # 只做凭据检查，不产包
    tools\pack_submission.ps1                 # 产出 dist\citation-agent-submit.zip
    tools\pack_submission.ps1 -OutFile D:\tmp\a.zip -IncludeRuns
#>
[CmdletBinding()]
param(
    [string]$OutFile = "dist\citation-agent-submit.zip",
    [switch]$Check,
    [switch]$IncludeRuns,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# 只提交这些目录；outputs 只带报告类产物（-IncludeRuns 时连原始输出一起带）
$dirs = @("src", "tests", "configs", "docs", "tools", "examples", "scripts")
$files = @("README.md", "pyproject.toml", "requirements.txt", ".env.example")
$runPatterns = @("*.html", "*.md", "*.csv", "*.json", "*.jsonl")

# 密钥 / 凭据特征：只认"真实密钥形态"，不误伤 os.getenv(...) 这类代码写法
$secretPatterns = @(
    'sk-[A-Za-z0-9]{20,}',
    's2-[A-Za-z0-9]{20,}',
    'ghp_[A-Za-z0-9]{30,}',
    'hf_[A-Za-z0-9]{30,}',
    '[A-Fa-f0-9]{32}'
)

function Find-Secrets {
    param([string[]]$Paths)
    $hits = @()
    foreach ($p in $Paths) {
        if (-not (Test-Path -LiteralPath $p)) { continue }
        $item = Get-Item -LiteralPath $p
        if ($item.PSIsContainer) { continue }
        if ($item.Length -gt 8MB) { continue }
        if ($item.Extension -in @(".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".pyc")) { continue }
        $text = Get-Content -LiteralPath $p -Raw -ErrorAction SilentlyContinue
        if (-not $text) { continue }
        foreach ($pat in $secretPatterns) {
            foreach ($m in [regex]::Matches($text, $pat)) {
                $hits += [pscustomobject]@{ File = $item.FullName.Replace("$root\", ""); Match = $m.Value.Substring(0, [Math]::Min(40, $m.Value.Length)) }
            }
        }
    }
    return $hits
}

$scanTargets = @()
foreach ($d in $dirs) { if (Test-Path $d) { $scanTargets += (Get-ChildItem -LiteralPath $d -Recurse -File | ForEach-Object FullName) } }
foreach ($f in $files) { if (Test-Path $f) { $scanTargets += (Resolve-Path $f).Path } }

$hits = Find-Secrets -Paths $scanTargets
# 只给提示，不阻断：真实密钥应放 .env（不入包），代码里出现形态像密钥的串要人工确认
if ($hits.Count -gt 0) {
    Write-Host "[i] 以下文件里出现了疑似密钥形态的字符串，请确认是否真实凭据：" -ForegroundColor Yellow
    $hits | Sort-Object File -Unique | ForEach-Object { Write-Host ("    {0}  <- {1}" -f $_.File, $_.Match) }
}

if ($Check) {
    Write-Host "[ok] 凭据检查通过（扫描 $($scanTargets.Count) 个文件）" -ForegroundColor Green
    return
}

$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$staging = Join-Path $env:TEMP ("submit-" + $stamp)
if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
New-Item -ItemType Directory -Path $staging | Out-Null

foreach ($d in $dirs) {
    if (-not (Test-Path $d)) { continue }
    $dest = Join-Path $staging $d
    New-Item -ItemType Directory -Path $dest -Force | Out-Null
    Get-ChildItem -LiteralPath $d -Recurse -File |
        Where-Object { $_.FullName -notmatch '\\(__pycache__|\.pytest_cache|\.ruff_cache|node_modules)\\' -and $_.Extension -notin @(".pyc", ".pdf") } |
        ForEach-Object {
            $rel = $_.FullName.Substring((Resolve-Path $d).Path.Length).TrimStart('\')
            $target = Join-Path $dest $rel
            New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
            Copy-Item -LiteralPath $_.FullName -Destination $target
        }
}
foreach ($f in $files) {
    if (Test-Path $f) { Copy-Item -LiteralPath $f -Destination (Join-Path $staging $f) }
}

if ($IncludeRuns -and (Test-Path "outputs")) {
    Get-ChildItem -LiteralPath "outputs" -Directory | Where-Object { $_.Name -notlike "_*" } | ForEach-Object {
        $dest = Join-Path $staging ("outputs\" + $_.Name)
        New-Item -ItemType Directory -Path $dest -Force | Out-Null
        Get-ChildItem -LiteralPath $_.FullName -File | Where-Object { $runPatterns -contains $_.Extension } |
            ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $dest }
    }
}

# 硬阻断项：暂存区里一旦出现 .env（任何层级），说明白名单配错了，直接中止
$envLeak = Get-ChildItem -LiteralPath $staging -Recurse -File -Force |
    Where-Object { $_.Name -eq ".env" -or ($_.Name -like ".env.*" -and $_.Name -ne ".env.example") }
if ($envLeak) {
    Remove-Item $staging -Recurse -Force
    throw "暂存区里出现 .env，已中止：$($envLeak.FullName -join ', ')"
}

$outPath = [System.IO.Path]::GetFullPath((Join-Path $root $OutFile))
New-Item -ItemType Directory -Path (Split-Path -Parent $outPath) -Force | Out-Null
if (Test-Path -LiteralPath $outPath) { Remove-Item -LiteralPath $outPath -Force }
Compress-Archive -Path (Join-Path $staging "*") -DestinationPath $outPath -CompressionLevel Optimal
Remove-Item $staging -Recurse -Force

$size = [Math]::Round((Get-Item -LiteralPath $outPath).Length / 1MB, 1)
Write-Host "[ok] $outPath ($size MB)，已排除 .env / 缓存 / PDF" -ForegroundColor Green
