"""The public interface of the `delivery` module.

Other modules call functions in this file and nothing else in this package.

``notify(session, user_id, kind, payload)`` adds an in-app notification in the
caller's transaction and returns its id.
"""

from __future__ import annotations

from app.delivery.digest.notifications import notify

__all__ = ["notify"]
