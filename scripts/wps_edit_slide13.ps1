# 填写新增的第 13 页“目前的不足与可行的改进”
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public class ROT2 {
  [DllImport("oleaut32.dll", PreserveSig=false)] static extern void GetActiveObject(ref Guid rclsid, IntPtr rev, [MarshalAs(UnmanagedType.IUnknown)] out object ppunk);
  [DllImport("ole32.dll")] static extern int CLSIDFromProgID([MarshalAs(UnmanagedType.LPWStr)] string progId, out Guid clsid);
  public static object Get(string progId){ Guid clsid; CLSIDFromProgID(progId, out clsid); object o; GetActiveObject(ref clsid, IntPtr.Zero, out o); return o; }
}
'@

function Get-Shape($slide, [int]$id) {
  $n = $slide.Shapes.Count
  for ($i = 1; $i -le $n; $i++) {
    $sh = $slide.Shapes.Item($i)
    if ([int]$sh.Id -eq $id) { return $sh }
  }
  throw "shape id=$id not found"
}

function Set-One($slide, [int]$id, [string]$text) {
  $sh = Get-Shape $slide $id
  $sh.TextFrame.TextRange.Text = $text
}

function Set-Paras($slide, [int]$id, [string[]]$paras) {
  $sh = Get-Shape $slide $id
  $tr = $sh.TextFrame.TextRange
  $tr.Text = ($paras -join "`r")
  for ($i = 1; $i -le $paras.Count; $i++) {
    $p = $tr.Paragraphs($i)
    $idx = $paras[$i - 1].IndexOf([char]0xFF1A)
    if ($idx -gt 0) { $p.Characters(1, $idx).Font.Bold = -1 } else { $p.Font.Bold = 0 }
  }
}

$app = [ROT2]::Get('KWPP.Application')
$pres = $app.Presentations.Item(1)
"slides=$($pres.Slides.Count)"
$s13 = $pres.Slides.Item(13)

# 清掉新增页自带的空占位符
$ph = $null
for ($i = 1; $i -le $s13.Shapes.Count; $i++) {
  $sh = $s13.Shapes.Item($i)
  if ([int]$sh.Id -eq 2 -and $sh.Type -eq 14) { $ph = $sh }
}
if ($ph) { $ph.Delete(); "placeholder removed" }

Set-One  $s13 4  '目前的不足与可行的改进'
Set-One  $s13 5  '不足一｜覆盖不全'
Set-Paras $s13 7 @(
  '现状：414 篇尝试、354 篇解析成功；60 篇无全文、81 篇有全文无语境、25 篇标题不符。',
  '改进：取全文预算由 160 提高到 400，并启用已接入、默认关闭的 Clarivate/WoS 订阅源补付费墙文献。',
  '预期：重跑后只比较类别分布；解析成功率升至 90% 以上才重述覆盖结论。'
)
Set-One  $s13 8  '身份同样未闭合：名册 7725 条，仅 11 篇 ORCID 确认、49 篇为姓名命中。'
Set-One  $s13 9  '新增覆盖的条目单列，不与已验证的 242 条混算。'
Set-One  $s13 10 '不足二｜判定可靠性'
Set-Paras $s13 12 @(
  '现状：116 条上 F1 0.19／LLM 0.42／负向召回 0.38',
  '改进：负向先判是否指出局限，再归类别',
  '预期：同批 116 条回归，比 F1 与负向召回'
)
Set-One  $s13 13 '未超过 0.19 的改动不并入结论。'
Set-One  $s13 14 '判错原因逐条记录，作为下一轮规则迭代依据。'
Set-One  $s13 15 '不足三｜复核未闭合'
Set-Paras $s13 17 @(
  '现状：240 条结论栏为空，70 条补标未标人工确认',
  '改进：完成 240 条复核，接机构主页补身份',
  '预期：复核子集单独报数，全量仍标注初判'
)
Set-One  $s13 18 '复核率与身份确认率写入 run_meta，与结论分列陈述。'
Set-One  $s13 19 '复核完成的子集单独报数，不并入全量统计。'
Set-One  $s13 21 '改进的验收口径'
Set-One  $s13 22 '三项改进都以同一批 116 条标注与同口径指标验收，改动前后可直接对比，不引入外部评测集。'
Set-One  $s13 24 '推进顺序：先复核、再补身份、后扩预算；每步结论仍按证据编号可回查。'

$pres.Save()
"saved, slides=$($pres.Slides.Count)"
foreach ($sh in $s13.Shapes) {
  if ($sh.HasTextFrame -eq -1 -and $sh.TextFrame.HasText -eq -1) {
    $t = $sh.TextFrame.TextRange.Text -replace "`r", ' / '
    if ($t.Trim().Length -gt 0) { "id=$($sh.Id) | $t" }
  }
}
