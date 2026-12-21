"""Errors any feature raises for bad input or a page that is out of date."""

from __future__ import annotations



class InputError(ValueError):
    """Raised when bill, payment, or credit-note validation fails."""


class VersionConflictError(ValueError):
    """Raised when optimistic-lock version check detects another user saved first."""

    def __init__(self, entity_id: str, updated_by: str, updated_at: str) -> None:
        self.bill_id = entity_id
        self.updated_by = updated_by
        self.updated_at = updated_at
        super().__init__(f"Updated by {updated_by} at {updated_at}. Reload the page before saving.")
