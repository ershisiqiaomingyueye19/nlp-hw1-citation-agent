"""兼容入口：真正实现在 `citation_agent.dashboard_view`。

保留这个脚本是为了让"没装包、只想双击运行"的场景也能用：
    python scripts/open_dashboard.py [--run DIR] [--port 8765] [--file] [--list]
装了包之后可以直接用控制台命令 `citation-dashboard`。
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from citation_agent.dashboard_view import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())