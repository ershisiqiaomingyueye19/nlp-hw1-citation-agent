import pathlib
import re
import subprocess

for run in ("test_yukai", "live_v21"):
    html = pathlib.Path(f"outputs/{run}/dashboard.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    p = pathlib.Path(f"outputs/_logs/dash_{run}_new.js")
    p.write_text(scripts[-1], encoding="utf-8")
    res = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
    print(run, "JS:", res.stderr[:800] or "OK", "| gnode", html.count('class="gnode"'), "| labels", html.count('class="nlabel"'))