"""Integration boundaries, not implementations of external services.

Authenticated connectors supply actor identity. This reference's actor strings
are assertions for tests, not authentication credentials.
"""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class RuntimeIdentity:
    provider: str
    account_ref: str
    session_id: str
    manual_sha256: str


@dataclass(frozen=True)
class SendResult:
    outcome: Literal["not_sent", "uncertain"]
    evidence_id: str


class AgentRuntime(Protocol):
    def ask(self, *, role: str, identity: RuntimeIdentity, context: dict) -> dict:
        """Return a proposed action or explicit reply; never infer approval from prose."""
        ...


class DeliveryChannel(Protocol):
    def send(self, *, delivery_id: str, destination: str, path: str, sha256: str) -> SendResult:
        """Use stable delivery_id; an acknowledged click is still uncertain."""
        ...

    def reconcile(self, *, delivery_id: str, destination: str, sha256: str) -> dict | None:
        """Return independent receiver evidence, or None when unconfirmed."""
        ...


class Device(Protocol):
    def perform(self, *, resource_id: str, instruction: dict) -> dict:
        """Execute a specified operation; return evidence without choosing business policy."""
        ...
