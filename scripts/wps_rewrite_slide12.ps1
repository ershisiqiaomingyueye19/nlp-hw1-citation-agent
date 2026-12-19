# 用 WPS COM 精确改写汇报 PPT 第 12 页，并新增第 13 页“目前的不足与可行的改进”
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public class ROT {
  [DllImport("oleaut32.dll", PreserveSig=false)] static extern void GetActiveObject(ref Guid rclsid, IntPtr rev, [MarshalAs(UnmanagedType.IUnknown)] out object ppunk);
  [DllImport("ole32.dll")] static extern int CLSIDFromProgID([MarshalAs(UnmanagedType.LPWStr)] string progId, out Guid clsid);
  public static object Get(string progId){ Guid clsid; CLSIDFromProgID(progId, out clsid); object o; GetActiveObject(ref clsid, IntPtr.Zero, out o); return o; }
}
'@

function Get-Shape($slide, [int]$id) {
  $n = $slide.Shapes.Count
  $seen = @()
  for ($i = 1; $i -le $n; $i++) {
    $sh = $slide.Shapes.Item($i)
    $seen += [int]$sh.Id
    if ([int]$sh.Id -eq $id) { return $sh }
  }
  throw "shape id=$id not found (count=$n ids=$($seen -join ','))"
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
    $idx = $paras[$i - 1].IndexOf([char]0xFF1A)   # 全角冒号
    if ($idx -gt 0) { $p.Characters(1, $idx).Font.Bold = -1 } else { $p.Font.Bold = 0 }
  }
}

$app = [ROT]::Get('KWPP.Application')
$pres = $app.Presentations.Item(1)
"before: slides=$($pres.Slides.Count)"

# ---------- 第 12 页：结论边界（改为严谨表述） ----------
$s12 = $pres.Slides.Item(12)
Set-One  $s12 4  '结论边界：已验证与未验证的部分'
Set-One  $s12 5  '三类损耗'
Set-Paras $s12 7 @(
  '无全文 60 篇：付费墙或无开放版本，用途记为未知，不计入判读分母。',
  '有全文无语境 81 篇：正文中无指向目标论文的可锚定句，未升格为实质引用。',
  '标题拒收 25 篇：解析文档与目标论文不符，删除而非降级。'
)
Set-One  $s12 8  '三类损耗成因不同（缺全文、缺句子、缺正确文档），分别计数，不合成单一留存率。'
Set-One  $s12 9  '分母写作 414 篇尝试与 354 篇解析成功；不以 1481 条候选或被引总数作分母。'
Set-One  $s12 10 '规则基线的位置'
Set-One  $s12 12 '扩标 116 条后，纯关键词规则 macro-F1 为 0.19（95% CI 0.14–0.30）；同一批条目上 LLM 判定为 0.42（0.33–0.61）。规则能识别「提到数据集」，不能区分「提到」与「使用」。'
Set-One  $s12 13 '词表判性质的上限即在此。'
Set-One  $s12 14 '0.19 为对照线：三字段判定与主语复核须在同一批条目上超过它。'
Set-One  $s12 15 '复核进度'
Set-One  $s12 17 '已完成扩标 116 条（人工 46 + 同口径补标 70）；补标逐条写明依据，句子可回查解析正文。'
Set-One  $s12 18 '补标由助手完成，未标注为人工确认；抽样 240 条的结论栏仍为空。判错集中于负向，召回 0.38。'
Set-One  $s12 19 '对照设计：同口径换学者重跑，比较类别分布，不比较被引总数。'
Set-One  $s12 22 '主语规则上线前，把「介绍这项工作总结」的句子记为方法采用；同批回读后降为背景，正向由 5 条改为 3 条，旧结论作废并在决策记录中留痕。'
Set-One  $s12 24 '适用范围：陈露老师四篇代表作；不外推至其他学者，「有全文但无语境」不记作负向证据。'

# ---------- 新增第 13 页：不足与改进（复制第 12 页版式） ----------
if ($pres.Slides.Count -eq 13) {
  $null = $s12.Duplicate()
} else {
  "skip duplicate: slides=$($pres.Slides.Count)"
}
$s13 = $pres.Slides.Item(13)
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
"after: slides=$($pres.Slides.Count)"

# ---------- 复核 ----------
foreach ($n in 12, 13, 14) {
  $s = $pres.Slides.Item($n)
  "===== slide $n ====="
  foreach ($sh in $s.Shapes) {
    if ($sh.HasTextFrame -eq -1 -and $sh.TextFrame.HasText -eq -1) {
      $t = $sh.TextFrame.TextRange.Text -replace "`r", ' / ' -replace "`n", ' / ' -replace "`v", ' / '
      if ($t.Trim().Length -gt 0) { "id=$($sh.Id) | $t" }
    }
  }
}
