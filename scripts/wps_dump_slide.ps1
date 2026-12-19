# 列出 WPS 客户端里打开的汇报 PPT 第 12/13 页形状（Id/Name/文本），用于精确改写
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public class ROT {
  [DllImport("oleaut32.dll", PreserveSig=false)] static extern void GetActiveObject(ref Guid rclsid, IntPtr rev, [MarshalAs(UnmanagedType.IUnknown)] out object ppunk);
  [DllImport("ole32.dll")] static extern int CLSIDFromProgID([MarshalAs(UnmanagedType.LPWStr)] string progId, out Guid clsid);
  public static object Get(string progId){ Guid clsid; CLSIDFromProgID(progId, out clsid); object o; GetActiveObject(ref clsid, IntPtr.Zero, out o); return o; }
}
'@
$app = [ROT]::Get('KWPP.Application')
$pres = $app.Presentations.Item(1)
"file=$($pres.FullName) slides=$($pres.Slides.Count)"
foreach ($n in 12, 13) {
  $s = $pres.Slides.Item($n)
  "===== slide $n ====="
  foreach ($sh in $s.Shapes) {
    $txt = ''
    if ($sh.HasTextFrame -eq -1 -and $sh.TextFrame.HasText -eq -1) {
      $txt = $sh.TextFrame.TextRange.Text -replace "`r", ' / ' -replace "`n", ' / ' -replace "`v", ' / '
    }
    "id=$($sh.Id) name=$($sh.Name) left=$([math]::Round($sh.Left,0)) top=$([math]::Round($sh.Top,0)) w=$([math]::Round($sh.Width,0)) h=$([math]::Round($sh.Height,0)) | $txt"
  }
}
