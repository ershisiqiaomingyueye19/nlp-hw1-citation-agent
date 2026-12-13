# 按 candidates.csv 下载可获取的 PDF：先 3 篇代表作，再每篇代表作取前 N 条被引文献。
# 输出：examples/manual/fulltext/*.pdf 、examples/manual/citlist/downloads.csv
param(
    [int]$PerRep = 20
)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

$root = 'D:\homework\自然语言处理\assignment1-citation-agent'
$ftDir = Join-Path $root 'examples\manual\fulltext'
New-Item -ItemType Directory -Force -Path $ftDir | Out-Null
$repDir = Join-Path $ftDir 'rep'
New-Item -ItemType Directory -Force -Path $repDir | Out-Null

$UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36'

function Get-Pdf {
    param([string]$Url, [string]$Dest)
    if (Test-Path -LiteralPath $Dest) { Remove-Item -LiteralPath $Dest -Force }
    $args = @('-sS', '-L', '--max-time', '90', '--max-filesize', '60000000', '-A', $UA, '-o', $Dest, $Url)
    $out = & curl.exe @args 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0 -or -not (Test-Path -LiteralPath $Dest)) {
        return [pscustomobject]@{ ok = $false; reason = "curl_exit=$code" }
    }
    $len = (Get-Item -LiteralPath $Dest).Length
    $head = [System.IO.File]::ReadAllBytes($Dest)[0..3]
    $magic = [System.Text.Encoding]::ASCII.GetString($head)
    if ($magic -ne '%PDF') {
        Remove-Item -LiteralPath $Dest -Force
        $outText = ($out | Out-String)
        return [pscustomobject]@{ ok = $false; reason = "not_pdf($($len)B)" }
    }
    return [pscustomobject]@{ ok = $true; bytes = $len; sha256 = (Get-FileHash -LiteralPath $Dest -Algorithm SHA256).Hash.ToLower() }
}

function Slug([string]$t) {
    if (-not $t) { return 'untitled' }
    $s = ($t -replace '[^A-Za-z0-9 ]', ' ').Trim() -split '\s+'
    $s = ($s | Select-Object -First 5) -join '-'
    if ($s.Length -gt 48) { $s = $s.Substring(0, 48) }
    return $s.ToLower()
}

$rows = New-Object System.Collections.Generic.List[object]

# ---- 1) 三篇代表作本体 ----
$repPdfs = @(
    @{ key = 'lgesql';  name = 'LGESQL';  url = 'https://aclanthology.org/2021.acl-long.198.pdf';  doi = '10.18653/v1/2021.acl-long.198' },
    @{ key = 'websrc';  name = 'WebSRC';  url = 'https://aclanthology.org/2021.emnlp-main.343.pdf'; doi = '10.18653/v1/2021.emnlp-main.343' },
    @{ key = 'chemdfm'; name = 'ChemDFM'; url = 'https://arxiv.org/pdf/2401.14818';                doi = '10.1016/j.xcrp.2025.102523' }
)
foreach ($p in $repPdfs) {
    $dest = Join-Path $repDir ("rep_{0}.pdf" -f $p.key)
    $r = Get-Pdf -Url $p.url -Dest $dest
    $status = if ($r.ok) { 'ok' } else { 'fail' }
    Write-Host ("[rep] {0,-8} {1} {2}" -f $p.name, $status, $(if ($r.ok) { "$([math]::Round($r.bytes/1KB))KB" } else { $r.reason }))
    $rows.Add([pscustomobject]@{
        group = 'REP'; rep = $p.key; idx = 0; title = $p.name; year = ''; venue = ''
        doi = $p.doi; pdfUrl = $p.url; status = $status; bytes = $(if ($r.ok) { $r.bytes } else { 0 })
        sha256 = $(if ($r.ok) { $r.sha256 } else { '' }); note = $(if ($r.ok) { '' } else { $r.reason })
    })
}

# ---- 2) 每篇代表作的前 N 条被引文献 ----
$cands = Import-Csv -LiteralPath (Join-Path $root 'examples\manual\citlist\candidates.csv')
foreach ($g in @('lgesql', 'websrc', 'chemdfm')) {
    $pick = @($cands | Where-Object { $_.rep -eq $g -and $_.pdfUrl } | Select-Object -First $PerRep)
    $i = 0
    foreach ($c in $pick) {
        $i++
        $dest = Join-Path $ftDir ("{0}_{1:d2}_{2}.pdf" -f $g, $i, (Slug $c.title))
        $r = Get-Pdf -Url $c.pdfUrl -Dest $dest
        $status = if ($r.ok) { 'ok' } else { 'fail' }
        $rows.Add([pscustomobject]@{
            group = 'CITED'; rep = $g; idx = $i; title = $c.title; year = $c.year; venue = $c.venue
            doi = $c.doi; pdfUrl = $c.pdfUrl; status = $status; bytes = $(if ($r.ok) { $r.bytes } else { 0 })
            sha256 = $(if ($r.ok) { $r.sha256 } else { '' }); note = $(if ($r.ok) { '' } else { $r.reason })
        })
        Write-Host ("[{0} {1:d2}] {2} {3}" -f $g, $i, $status, ($c.title.Substring(0, [math]::Min(60, $c.title.Length))))
    }
}

$dlCsv = Join-Path $root 'examples\manual\citlist\downloads.csv'
$rows | Export-Csv -LiteralPath $dlCsv -NoTypeInformation -Encoding utf8
$ok = @($rows | Where-Object { $_.status -eq 'ok' }).Count
Write-Host ("[done] 共 {0} 次尝试，成功 {1}，失败 {2}" -f $rows.Count, $ok, ($rows.Count - $ok))
Write-Host ("[saved] " + $dlCsv)