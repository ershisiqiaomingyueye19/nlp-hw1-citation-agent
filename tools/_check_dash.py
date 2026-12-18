import re
from pathlib import Path

h = Path("outputs/live_1218_titles4/dashboard.html").read_text(encoding="utf-8")
for m in re.findall(r'aria-label="([^"]*)"', h):
    if "头衔" in m or "定位" in m:
        print(m)
