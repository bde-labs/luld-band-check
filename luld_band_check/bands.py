"""Band maths: width, rounding and the overnight bands. All Decimal, no floats."""
from datetime import time
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_HALF_UP
from typing import Optional, Tuple

from .model import Settings, Symbol

ZERO = Decimal(0)
THREE = Decimal(3)
LOW_EDGE = Decimal("0.75")
CAP = Decimal("0.15")
SESSION_START = time(9, 30)
FIRST_REF_END = time(9, 35)
SESSION_END = time(16, 0)
DOUBLE_MINUTES = 25


def session_end(settings: Settings) -> time:
    return settings.early_close if settings.early_close is not None else SESSION_END


def doubled(settings: Settings, sym: Symbol, at: time) -> bool:
    """Close-only doubling: the last 25 minutes of the session, Tier 1 and Tier 2 with prev_close of 3.00 or less. Never at the open."""
    end = session_end(settings)
    start = time((end.hour * 60 + end.minute - DOUBLE_MINUTES) // 60, (end.hour * 60 + end.minute - DOUBLE_MINUTES) % 60)
    if not start <= at < end:
        return False
    return sym.tier == 1 or sym.prev_close <= THREE


def percent(sym: Symbol) -> Optional[Decimal]:
    """The percentage picked from prev_close, or None below 0.75 (lesser of 0.15 and 75 percent of the reference)."""
    if sym.prev_close < LOW_EDGE:
        return None
    if sym.prev_close > THREE:
        base = Decimal("0.05") if sym.tier == 1 else Decimal("0.10")
    else:
        base = Decimal("0.20")
    return base * sym.leverage if sym.tier == 2 and sym.etp else base


def width(settings: Settings, sym: Symbol, ref: Decimal, at: time) -> Decimal:
    pct = percent(sym)
    w = min(CAP, ref * Decimal("0.75")) if pct is None else ref * pct
    return w * 2 if doubled(settings, sym, at) else w


def tick_for(settings: Settings, price: Decimal) -> Decimal:
    return settings.tick_ge_1 if price >= 1 else settings.tick_lt_1


def round_band(settings: Settings, price: Decimal, lower: bool) -> Decimal:
    tick = tick_for(settings, price)
    if settings.mode == "half_up":
        rule = ROUND_HALF_UP
    elif settings.mode == "half_even":
        rule = ROUND_HALF_EVEN
    elif settings.mode == "down":
        rule = ROUND_DOWN
    else:
        rule = ROUND_CEILING if lower else ROUND_FLOOR
    return (price / tick).to_integral_value(rounding=rule) * tick


def with_mode(settings: Settings, mode: str) -> Settings:
    other = Settings(settings.symbols, mode, settings.tick_ge_1, settings.tick_lt_1, settings.early_close, settings.overnight, settings.snapshot,
                     settings.negative_lower)
    return other


def regular_bands(settings: Settings, sym: Symbol, ref: Decimal, at: time) -> Tuple[Decimal, Decimal]:
    w = width(settings, sym, ref, at)
    return round_band(settings, max(ZERO, ref - w), True), round_band(settings, ref + w, False)


def raw_overnight_bands(sym: Symbol, close: Decimal, consolidated: Decimal) -> Tuple[Decimal, Decimal]:
    """Unrounded overnight bands before negative-lower policy or tick rounding."""
    lev = sym.leverage if sym.etp else 1
    floor = Decimal(1) if close < 1 else THREE
    low, high = min(close, consolidated), max(close, consolidated)
    lower = low - max(low * Decimal("0.20") * lev, floor)
    upper = high + max(high * Decimal("0.20") * lev, floor)
    return lower, upper


def overnight_bands(settings: Settings, sym: Symbol, close: Decimal, consolidated: Decimal) -> Tuple[Decimal, Decimal]:
    """Overnight bands rounded by the declared mode, applying floor_zero before rounding when configured."""
    raw_lower, raw_upper = raw_overnight_bands(sym, close, consolidated)
    if raw_lower < 0 and settings.negative_lower == "floor_zero":
        lower = ZERO
    else:
        lower = round_band(settings, raw_lower, True)
        if lower == 0:
            lower = ZERO
    return lower, round_band(settings, raw_upper, False)


def fmt(settings: Settings, price: Decimal) -> str:
    tick = tick_for(settings, price)
    places = max(0, -tick.normalize().as_tuple().exponent)
    return "%s" % price.quantize(Decimal(1).scaleb(-places))
