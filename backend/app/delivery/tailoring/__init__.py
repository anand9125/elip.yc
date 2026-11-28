"""Resume tailoring: rewrite a resume's wording for one job, invent nothing.

Public interface: :mod:`app.delivery.tailoring.service`. The pure pieces
(drafting, grounding, applying edits, the PDF) have no database access, so
the eval suite and tests can call them directly.
"""
