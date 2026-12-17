"""薄壳入口：真正实现在 ``citation_agent.web``。

没装包、只想双击运行的场景用它；装了包可以直接用控制台命令 ``citation-dashboard``
或 ``python -m citation_agent.web``。
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from citation_agent.web import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
