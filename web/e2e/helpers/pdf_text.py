"""E2E helper: the text of a PDF, as one JSON line. Run from `backend/`:

    uv run python ../web/e2e/helpers/pdf_text.py <file.pdf>
"""

from __future__ import annotations

import json
import sys

from pypdf import PdfReader

print(json.dumps({"text": "\n".join(p.extract_text() or "" for p in PdfReader(sys.argv[1]).pages)}))
