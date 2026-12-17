"""薄壳入口：真正实现在 ``citation_agent.tools.verify_gold_quotes``。

保留是为了兼容既有命令行习惯；装了包之后也可以：
    python -m citation_agent.tools.verify_gold_quotes <同样的参数>
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from citation_agent.tools.verify_gold_quotes import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
