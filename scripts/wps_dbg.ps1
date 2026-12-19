$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public class ROTdbg {
  [DllImport("oleaut32.dll", PreserveSig=false)] static extern void GetActiveObject(ref Guid rclsid, IntPtr rev, [MarshalAs(UnmanagedType.IUnknown)] out object ppunk);
  [DllImport("ole32.dll")] static extern int CLSIDFromProgID([MarshalAs(UnmanagedType.LPWStr)] string progId, out Guid clsid);
  public static object Get(string progId){ Guid clsid; CLSIDFromProgID(progId, out clsid); object o; GetActiveObject(ref clsid, IntPtr.Zero, out o); return o; }
}
'@
$app = [ROTdbg]::Get('KWPP.Application')
$pres = $app.Presentations.Item(1)
"pres=$($pres.Name) slides=$($pres.Slides.Count)"
$s12 = $pres.Slides.Item(12)
"slide12 type=$($s12.GetType().FullName)"
"shapes=$($s12.Shapes.Count)"
$ids = @()
for ($i = 1; $i -le $s12.Shapes.Count; $i++) { $ids += [int]$s12.Shapes.Item($i).Id }
"ids=" + ($ids -join ',')
