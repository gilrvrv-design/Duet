"""Composition: a text request becomes a checked Song (spec §5.1)."""

from duet.songwriter.compose.service import CompositionRequest, CompositionResult, compose

__all__ = ["CompositionRequest", "CompositionResult", "compose"]
