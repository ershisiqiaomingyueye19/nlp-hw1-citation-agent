# 并行下载：3 篇代表作 + 每篇代表作前 N 条可获取全文的被引文献（幂等，已存在且校验通过则跳过）
param(
    [int]$PerRep = 20,
    [int]$Throttle = 6
)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

$root = 'D:\homework\自然语言处理\assignment1-citation-agent'
$ftDir = Join-Path $root 'examples\manual\fulltext'
$repDir = Join-Path $ftDir 'rep'
New-Item -ItemType Directory -Force -Path $ftDir, $repDir | Out-Null
$UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36'

function Slug([string]$t) {
    if (-not $t) { return 'untitled' }
    $s = ($t -replace '[^A-Za-z0-9 ]', ' ').Trim() -split '\s+'
    $s = ($s | Select-Object -First 5) -join '-'
    if ($s.Length -gt 48) { $s = $s.Substring(0, 48) }
    return $s.ToLower()
}

$tasks = New-Object System.Collections.Generic.List[object]
$tasks.Add([pscustomobject]@{ group='REP'; rep='lgesql';  idx=0; title='LGESQL';  year=''; venue=''; doi='10.18653/v1/2021.acl-long.198';  url='https://aclanthology.org/2021.acl-long.198.pdf';  dest=(Join-Path $repDir 'rep_lgesql.pdf') })
$tasks.Add([pscustomobject]@{ group='REP'; rep='websrc';  idx=0; title='WebSRC';  year=''; venue=''; doi='10.18653/v1/2021.emnlp-main.343'; url='https://aclanthology.org/2021.emnlp-main.343.pdf'; dest=(Join-Path $repDir 'rep_websrc.pdf') })
$tasks.Add([pscustomobject]@{ group='REP'; rep='chemdfm'; idx=0; title='ChemDFM'; year=''; venue=''; doi='10.1016/j.xcrp.2025.102523'; url='https://arxiv.org/pdf/2401.14818'; dest=(Join-Path $repDir 'rep_chemdfm.pdf') })

$cands = Import-Csv -LiteralPath (Join-Path $root 'examples\manual\citlist\candidates.csv')
foreach ($g in @('lgesql','websrc','chemdfm')) {
    $pick = @($cands | Where-Object { $_.rep -eq $g -and $_.pdfUrl } | Select-Object -First $PerRep)
    $i = 0
    foreach ($c in $pick) {
        $i++
        $tasks.Add([pscustomobject]@{
            group='CITED'; rep=$g; idx=$i; title=$c.title; year=$c.year; venue=$c.venue; doi=$c.doi
            url=$c.pdfUrl; dest=(Join-Path $ftDir ("{0}_{1:d2}_{2}.pdf" -f $g, $i, (Slug $c.title)))
        })
    }
}

Write-Host ("[plan] {0} 个下载任务，并发 {1}" -f $tasks.Count, $Throttle)

$results = $tasks | ForEach-Object -Parallel {
    $t = $_
    $dest = $t.dest
    $ua = $using:UA
    if (Test-Path -LiteralPath $dest) {
        $len0 = (Get-Item -LiteralPath $dest).Length
        if ($len0 -gt 20000) {
            $h0 = [System.IO.File]::ReadAllBytes($dest)[0..3]
            if ([System.Text.Encoding]::ASCII.GetString($h0) -eq '%PDF') {
                return [pscustomobject]@{ task=$t; status='cached'; bytes=$len0; sha256=(Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLower(); note='' }
            }
        }
        Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
    }
    & curl.exe -sS -L --connect-timeout 12 --max-time 70 --max-filesize 60000000 -A $ua -o $dest $t.url 2>$null | Out-Null
    $code = $LASTEXITCODE
    if ($code -ne 0 -or -not (Test-Path -LiteralPath $dest)) {
        return [pscustomobject]@{ task=$t; status='fail'; bytes=0; sha256=''; note="curl_exit=$code" }
    }
    $len = (Get-Item -LiteralPath $dest).Length
    $h = [System.IO.File]::ReadAllBytes($dest)[0..3]
    if ([System.Text.Encoding]::ASCII.GetString($h) -ne '%PDF') {
        Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
        return [pscustomobject]@{ task=$t; status='fail'; bytes=$len; sha256=''; note="not_pdf($len B)" }
    }
    return [pscustomobject]@{ task=$t; status='ok'; bytes=$len; sha256=(Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLower(); note='' }
} -ThrottleLimit $Throttle

$rows = foreach ($r in $results) {
    [pscustomobject]@{
        group=$r.task.group; rep=$r.task.rep; idx=$r.task.idx; title=$r.task.title; year=$r.task.year
        venue=$r.task.venue; doi=$r.task.doi; pdfUrl=$r.task.url; status=$r.status; bytes=$r.bytes
        sha256=$r.sha256; note=$r.note; file=(Split-Path -Leaf $r.task.dest)
    }
}
$dlCsv = Join-Path $root 'examples\manual\citlist\downloads.csv'
$rows | Sort-Object group, rep, idx | Export-Csv -LiteralPath $dlCsv -NoTypeInformation -Encoding utf8

$ok = @($rows | Where-Object { $_.status -in @('ok','cached') }).Count
Write-Host ("[done] 任务 {0}，成功 {1}，失败 {2}" -f @($rows).Count, $ok, (@($rows).Count - $ok))
$rows | Where-Object { $_.status -eq 'fail' } | Group-Object rep | ForEach-Object { Write-Host ("  fail {0}: {1}" -f $_.Name, $_.Count) }
Write-Host ("[saved] " + $dlCsv)