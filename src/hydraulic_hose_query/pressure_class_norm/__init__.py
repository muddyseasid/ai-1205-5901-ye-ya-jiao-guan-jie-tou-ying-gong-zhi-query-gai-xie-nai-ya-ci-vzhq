"""M2: EN853/EN856/SAE100R working pressure unit normalization and 4:1 burst ratio mapping."""

from .contracts import PressureEnvelope, PressureNormalizationResult, SeriesSpec
from .service import PressureClassNormService

__all__ = [
    "PressureClassNormService",
    "PressureEnvelope",
    "PressureNormalizationResult",
    "SeriesSpec",
]
