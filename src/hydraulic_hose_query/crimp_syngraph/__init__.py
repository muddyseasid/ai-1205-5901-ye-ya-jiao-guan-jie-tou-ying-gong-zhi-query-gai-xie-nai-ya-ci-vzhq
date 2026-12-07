"""M3: Crimp synonym graph Tarjan SCC cycle-breaking, constrained beam rewrite, and downrate guard."""

from .contracts import (
    CrimpCycleAudit,
    DownrateBlockReceipt,
    RewriteBranch,
    RewriteTreeResult,
    SynonymEdge,
)
from .service import CrimpSyngraphService, StaleEditionError

__all__ = [
    "CrimpCycleAudit",
    "CrimpSyngraphService",
    "DownrateBlockReceipt",
    "RewriteBranch",
    "RewriteTreeResult",
    "StaleEditionError",
    "SynonymEdge",
]
