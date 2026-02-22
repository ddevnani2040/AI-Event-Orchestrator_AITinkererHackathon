"""Scoring system: individual satisfaction, aggregate scores, and adaptive weights."""

# These modules are built by Session 2 and may not exist yet.
# Import them conditionally so that other sessions can run independently.
try:
    from src.scoring.individual import compute_satisfaction, compute_crowd_energy
except ImportError:
    compute_satisfaction = None  # type: ignore[assignment,misc]
    compute_crowd_energy = None  # type: ignore[assignment,misc]

try:
    from src.scoring.aggregate import compute_overall_satisfaction
except ImportError:
    compute_overall_satisfaction = None  # type: ignore[assignment,misc]

try:
    from src.scoring.context_weights import VibeState, adjust_weights
except ImportError:
    VibeState = None  # type: ignore[assignment,misc]
    adjust_weights = None  # type: ignore[assignment,misc]

__all__ = [
    "compute_satisfaction",
    "compute_crowd_energy",
    "compute_overall_satisfaction",
    "VibeState",
    "adjust_weights",
]
