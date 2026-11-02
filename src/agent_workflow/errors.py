"""Conflicts between requested actions and persisted facts."""


class Conflict(RuntimeError):
    """The requested action conflicts with current facts or authorization."""
