# 重试失败项：arxiv 单连接很慢，放宽单文件时限、降低并发。
param(
    [int]$Throttle = 3,
    [int]$MaxTime = 300
)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$root = 'D:\homework\自然语言处理\assignment1-citation-agent'
$UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36'
$dlCsv = Join-Path $root 'examples\manual\citlist\downloads.csv'
$dl = @(Import-Csv -LiteralPath $dlCsv)

# 清理失败留下的残缺文件
foreach ($r in ($dl | Where-Object { $_.status -eq 'fail' })) {
    $p = Join-Path $root ('examples\manual\fulltext\' + $(if ($r.group -eq 'REP') { 'rep\' } else { '' }) + $r.file)
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }
}

$todo = @($dl | Where-Object { $_.status -eq 'fail' })
Write-Host ("[retry] {0} 个待重试，并发 {1}，单文件 {2}s" -f $todo.Count, $Throttle, $MaxTime)

$res = $todo | ForEach-Object -Parallel {
    $r = $_
    $root = $using:root
    $ua = $using:UA
    $mt = $using:MaxTime
    $dest = Join-Path $root ('examples\manual\fulltext\' + $(if ($r.group -eq 'REP') { 'rep\' } else { '' }) + $r.file)
    & curl.exe -sS -L --connect-timeout 20 --max-time $mt --max-filesize 80000000 -A $ua -o $dest $r.pdfUrl 2>$null | Out-Null
    $code = $LASTEXITCODE
    if ($code -ne 0 -or -not (Test-Path -LiteralPath $dest)) {
        return [pscustomobject]@{ file=$r.file; ok=$false; bytes=0; sha256=''; note="curl_exit=$code" }
    }
    $len = (Get-Item -LiteralPath $dest).Length
    $h = [System.IO.File]::ReadAllBytes($dest)[0..3]
    if ([System.Text.Encoding]::ASCII.GetString($h) -ne '%PDF') {
        Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
        return [pscustomobject]@{ file=$r.file; ok=$false; bytes=$len; sha256=''; note="not_pdf($len B)" }
    }
    return [pscustomobject]@{ file=$r.file; ok=$true; bytes=$len; sha256=(Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLower(); note='' }
} -ThrottleLimit $Throttle

foreach ($x in $res) {
    $row = $dl | Where-Object { $_.file -eq $x.file } | Select-Object -First 1
    if ($row) {
        $row.status = if ($x.ok) { 'ok' } else { 'fail' }
        $row.bytes = $x.bytes
        $row.sha256 = $x.sha256
        $row.note = $x.note
    }
}
$dl | Sort-Object group, rep, idx | Export-Csv -LiteralPath $dlCsv -NoTypeInformation -Encoding utf8

$okNow = @($dl | Where-Object { $_.status -in @('ok','cached') }).Count
Write-Host ("[after retry] 成功 {0} / {1}，仍失败 {2}" -f $okNow, $dl.Count, ($dl.Count - $okNow))
$dl | Where-Object { $_.status -eq 'fail' } | ForEach-Object { Write-Host ("  STILL FAIL: " + $_.title + "  <- " + $_.pdfUrl) }