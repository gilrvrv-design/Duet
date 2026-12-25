"""Composition: a text request becomes a checked Song (spec §5.1)."""

from duet.songwriter.compose.conversation import CompositionRequest, CompositionResult
from duet.songwriter.compose.service import compose

__all__ = ["CompositionRequest", "CompositionResult", "compose"]
