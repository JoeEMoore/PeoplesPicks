"""A* filter search over Reddit consensus strategy knobs.

Season split defaults (documented for CLI / search):

- **Train:** ``completed_seasons()`` minus the latest completed season.
  Example: if completed are 2021–2025, train = 2021–2024.
- **Search holdout (``h``):** that reserved latest completed season
  (e.g. 2025 REG). Never the 2026 marketing / claim holdout.
- **Blind holdout:** 2026 W1–W4 via existing holdout caches/scripts —
  evaluated **once** after search freezes; never used inside neighbor
  acceptance or ``h``.
"""

from nflbets.search.filter_config import FilterConfig, neighbors
from nflbets.search.evaluate import EvalResult, evaluate_config
from nflbets.search.astar import AStarResult, run_astar

__all__ = [
    "FilterConfig",
    "neighbors",
    "EvalResult",
    "evaluate_config",
    "AStarResult",
    "run_astar",
]
