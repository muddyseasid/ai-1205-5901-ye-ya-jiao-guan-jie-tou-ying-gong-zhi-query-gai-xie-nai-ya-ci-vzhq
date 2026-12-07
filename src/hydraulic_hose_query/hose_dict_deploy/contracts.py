"""Public contracts for dictionary edition payloads, WAL state, and invalidation broadcasts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DictionaryEditionPayload:
    """Canonical dictionary edition bundle hashed for config_hash consistency."""

    edition_id: str
    synonym_edges: tuple[dict[str, Any], ...]
    mining_zone_windows: tuple[dict[str, Any], ...]
    catalog_items: tuple[dict[str, Any], ...]
    policies: dict[str, Any] = field(default_factory=dict)

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "edition_id": self.edition_id,
            "synonym_edges": [dict(edge) for edge in self.synonym_edges],
            "mining_zone_windows": [dict(win) for win in self.mining_zone_windows],
            "catalog_items": [dict(item) for item in self.catalog_items],
            "policies": dict(self.policies),
        }


@dataclass(frozen=True)
class EditionStateSnapshot:
    """Current active edition metadata persisted in SQLite WAL."""

    revision: int
    active_edition_id: str
    config_hash: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "active_edition_id": self.active_edition_id,
            "config_hash": self.config_hash,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class EditionBroadcast:
    """Invalidation event emitted to downstream modules after deploy or rollback."""

    action: str
    edition_id: str
    from_revision: int
    to_revision: int
    config_hash: str
    notified_modules: tuple[str, ...]
    operator: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "edition_id": self.edition_id,
            "from_revision": self.from_revision,
            "to_revision": self.to_revision,
            "config_hash": self.config_hash,
            "notified_modules": list(self.notified_modules),
            "operator": self.operator,
            "reason": self.reason,
        }
