"""Print the shared OpenAI spend ledger by session and purpose: ``make budget``.

``python -m scripts.budget add <session> <purpose> <cost> <note>`` enters a manual row.
"""

import asyncio
import sys

from app.llm.budget import _main

if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(sys.argv)))
