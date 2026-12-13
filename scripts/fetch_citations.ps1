# 抓取三篇代表作的后继引用列表（Semantic Scholar），去重，并解析可下载的 PDF 直链。
# 输出：examples/manual/citlist/candidates.csv
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$root = 'D:\homework\自然语言处理\assignment1-citation-agent'
$outDir = Join-Path $root 'examples\manual\citlist'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$reps = @(
    @{ key = 'lgesql';  doi = '10.18653/v1/2021.acl-long.198';  short = 'LGESQL' },
    @{ key = 'websrc';  doi = '10.18653/v1/2021.emnlp-main.343'; short = 'WebSRC' },
    @{ key = 'chemdfm'; doi = '10.1016/j.xcrp.2025.102523';      short = 'ChemDFM' }
)

$all = New-Object System.Collections.Generic.List[object]

foreach ($rep in $reps) {
    $offset = 0
    $n = 0
    while ($true) {
        $u = "https://api.semanticscholar.org/graph/v1/paper/DOI:$($rep.doi)/citations?fields=title,year,venue,externalIds,openAccessPdf&limit=100&offset=$offset"
        $r = $null
        for ($i = 0; $i -lt 3; $i++) {
            try { $r = Invoke-RestMethod -Uri $u -TimeoutSec 40; break }
            catch { Start-Sleep -Seconds 4 }
        }
        if (-not $r -or -not $r.data -or $r.data.Count -eq 0) { break }
        foreach ($d in $r.data) {
            $p = $d.citingPaper
            $ext = $p.externalIds
            $doi = if ($ext -and $ext.PSObject.Properties['DOI']) { $ext.DOI } else { '' }
            $arx = if ($ext -and $ext.PSObject.Properties['ArXiv']) { $ext.ArXiv } else { '' }
            $oa = if ($p.openAccessPdf -and $p.openAccessPdf.url) { $p.openAccessPdf.url } else { '' }
            $all.Add([pscustomobject]@{
                rep    = $rep.key
                rshort = $rep.short
                title  = ($p.title -replace '\s+', ' ').Trim()
                year   = $p.year
                venue  = $p.venue
                doi    = $doi
                arxiv  = $arx
                oaUrl  = $oa
            })
            $n++
        }
        if ($r.data.Count -lt 100) { break }
        $offset += 100
        Start-Sleep -Milliseconds 1200
    }
    Write-Host ("[fetch] {0}: {1} 条" -f $rep.short, $n)
}

# ---- 去重：同一 rep 内，标题归一后相同的（预印本 vs 正式版）只保留一条 ----
function NormTitle($t) { if (-not $t) { return '' }; ($t -replace '[^A-Za-z0-9]', '').ToLower() }

$groups = @{}
foreach ($c in $all) {
    $k = $c.rep + '|' + (NormTitle $c.title)
    if (-not $groups.ContainsKey($k)) { $groups[$k] = New-Object System.Collections.Generic.List[object] }
    $groups[$k].Add($c)
}

$kept = New-Object System.Collections.Generic.List[object]
$dupRemoved = 0
foreach ($k in $groups.Keys) {
    $g = $groups[$k]
    if ($g.Count -eq 1) { $kept.Add($g[0]); continue }
    $dupRemoved += ($g.Count - 1)
    # 优先保留有 arXiv 号或已有 PDF 直链的那条（通常信息更全）
    $best = $g | Sort-Object @{ Expression = { if ($_.arxiv) { 0 } elseif ($_.oaUrl) { 1 } else { 2 } } } | Select-Object -First 1
    $kept.Add($best)
}
Write-Host ("[dedupe] 原始 {0} 条，去除同题重复 {1} 条，保留 {2} 条" -f $all.Count, $dupRemoved, $kept.Count)

# ---- 解析可下载直链 ----
$email = 'nlp-course%40sjtu.edu.cn'
foreach ($c in $kept) {
    $pdf = ''
    if ($c.arxiv) { $pdf = "https://arxiv.org/pdf/$($c.arxiv)" }
    elseif ($c.oaUrl -match '\.pdf($|\?)') { $pdf = $c.oaUrl }
    elseif ($c.doi) {
        try {
            $u = "https://api.unpaywall.org/v2/$($c.doi)?email=$email"
            $r = Invoke-RestMethod -Uri $u -TimeoutSec 20
            if ($r.is_oa -and $r.best_oa_location -and $r.best_oa_location.url_for_pdf) {
                $pdf = $r.best_oa_location.url_for_pdf
            }
        } catch { }
        Start-Sleep -Milliseconds 120
    } elseif ($c.oaUrl) { $pdf = $c.oaUrl }
    $c | Add-Member -NotePropertyName pdfUrl -NotePropertyValue $pdf -Force
    $c | Add-Member -NotePropertyName doiUrl -NotePropertyValue $(if ($c.doi) { "https://doi.org/$($c.doi)" } else { '' }) -Force
}

$ordered = $kept | Sort-Object -Property @{ Expression = { [int]$_.year } } -Descending
$ordered = $ordered | Sort-Object -Property rep, @{ Expression = { if ($_.pdfUrl) { 0 } else { 1 } } } -Stable
$csv = Join-Path $outDir 'candidates.csv'
$ordered | Export-Csv -LiteralPath $csv -NoTypeInformation -Encoding utf8

foreach ($rep in $reps) {
    $sub = @($kept | Where-Object { $_.rep -eq $rep.key })
    $withPdf = @($sub | Where-Object { $_.pdfUrl }).Count
    Write-Host ("[result] {0}: 保留 {1} 条，其中有 PDF 直链 {2} 条" -f $rep.short, $sub.Count, $withPdf)
}
Write-Host ("[saved] " + $csv)