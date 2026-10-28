"""Durable workflow reference. Real model and phone adapters are intentionally separate."""

from .store import Conflict, Store

__all__ = ["Conflict", "Store"]
