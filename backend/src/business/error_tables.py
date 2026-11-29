"""Default bench error table.

Tolerances are absolute half-widths in each channel's documented unit.  The
defaults reflect a freshly calibrated bench.  Sites update them through the API
whenever the bench is recalibrated; every update becomes a new immutable
version, and the version in force is pinned onto every release sheet.
"""

from src.business.features import FEATURES

DEFAULT_LABEL = "台架出厂误差表"
DEFAULT_TOLERANCES = {
    "contact_milliohm": {"low": 0.21, "high": 0.21},
    "ripple_mv": {"low": 0.05, "high": 0.05},
    "dropout_ms": {"low": 0.01, "high": 0.01},
    "shield_milliohm": {"low": 0.31, "high": 0.31},
}
# Every channel is measured with an asymmetric band; ``low``/``high`` are the
# downward and upward half-widths in the channel's own unit.
TOLERANCE_FIELDS = ("low", "high")
# Documented measurement range per channel; reading boxes are clipped to it.
CHANNEL_LIMITS = {
    "contact_milliohm": (0.0, 400.0),
    "ripple_mv": (0.0, 120.0),
    "dropout_ms": (0.0, 25.0),
    "shield_milliohm": (0.0, 600.0),
}


def validate_tolerances(tolerances):
    """Validate an update payload and return it in canonical form."""
    from src.business.uncertainty import normalize_tolerances

    if not isinstance(tolerances, dict):
        raise ValueError("误差表应为按通道填写的对象。")
    unknown = set(tolerances) - set(FEATURES)
    if unknown:
        raise ValueError(f"误差表包含未知通道：{', '.join(sorted(unknown))}。")
    normalized = normalize_tolerances(tolerances)
    for key, (low, high) in normalized.items():
        floor, ceiling = CHANNEL_LIMITS[key]
        span = ceiling - floor
        if low > span or high > span:
            raise ValueError(f"「{FEATURES[key]}」的误差范围超出通道量程。")
    return {key: {"low": low, "high": high} for key, (low, high) in normalized.items()}


def tolerance_for(tolerances, key):
    """Canonical ``(low, high)`` for one channel, tolerant of missing entries."""
    item = tolerances.get(key) or {}
    return float(item.get("low", 0.0)), float(item.get("high", 0.0))
