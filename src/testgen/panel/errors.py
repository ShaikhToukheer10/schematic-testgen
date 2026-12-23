"""Errors that stop a panel pack from looking complete."""

from __future__ import annotations


class PanelError(Exception):
    """The panel drawing set cannot be turned into a complete technician pack."""


class PanelParseError(PanelError):
    """A classified table page could not be parsed."""

    def __init__(self, page: int, message: str) -> None:
        self.page = page
        super().__init__(f"Page {page}: {message}")
