"""python -m citation_agent.web：等价于控制台命令 citation-dashboard。"""

import sys

from .app import main

if __name__ == "__main__":
    sys.exit(main())
