"""Explicit allowlist of internal prediction services, independent of HTTP."""

from .damped_trend import DAMPED_TREND
from .persistence import PERSISTENCE
from .recent_change import RECENT_CHANGE


ALGORITHMS = {a.name: a for a in (PERSISTENCE, DAMPED_TREND, RECENT_CHANGE)}
