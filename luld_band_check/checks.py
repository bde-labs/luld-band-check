"""The five checks, run over the events in file order. One state object per symbol."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .bands import (FIRST_REF_END, SESSION_START, ZERO, fmt, percent, raw_overnight_bands, regular_bands, round_band, session_end,
                    tick_for, with_mode)
from .model import Event, Settings, Symbol

PARAM = "parameter"
REF = "reference-price"
BANDS = "bands-and-rounding"
STATE = "trade-quote-state"
NIGHT = "overnight-and-check"
EXEMPT = ("opening", "reopening", "closing")
OVERNIGHT_START = date(2026, 12, 6)
HOLD = timedelta(seconds=30)
WINDOW = timedelta(minutes=5)
LIMIT_INFO = timedelta(seconds=15)
Bands = Tuple[Decimal, Decimal]


class Finding:
    def __init__(self, sym: str, when: datetime, check: str, severity: str, message: str) -> None:
        self.sym, self.when, self.check, self.severity, self.message = sym, when, check, severity, message

    def line(self) -> str:
        return "%s %s %s %s: %s" % (self.sym, self.when.isoformat(), self.check, self.severity, self.message)


class State:
    def __init__(self, sym: Symbol) -> None:
        self.sym = sym
        self.ref = sym.prev_close
        self.established = False
        self.last_update: Optional[datetime] = None
        self.trades: List[Tuple[datetime, Decimal]] = []
        self.closes: List[Tuple[datetime, Decimal]] = []
        self.limit_since: Optional[datetime] = None
        self.last_seen: Optional[datetime] = None
        self.key: Optional[Tuple[str, Optional[date]]] = None
        self.announced: Dict[str, bool] = {}
        self.night: Dict[date, Optional[Bands]] = {}


def mean(prices: List[Decimal]) -> Decimal:
    return sum(prices, ZERO) / len(prices)


def money(settings: Settings, v: Decimal) -> str:
    return fmt(settings, v)


def session_of(when: datetime) -> Tuple[str, Optional[date]]:
    t = when.time()
    if t >= time(21, 0):
        return "night", when.date()
    if t < time(4, 0):
        return "night", when.date() - timedelta(days=1)
    if SESSION_START <= t < time(16, 0):
        return "day", when.date()
    return "none", None


def run(settings: Settings, events: List[Event]) -> List[Finding]:
    out: List[Finding] = []
    states: Dict[str, State] = {n: State(s) for n, s in settings.symbols.items()}

    def add(e: Event, check: str, sev: str, msg: str) -> None:
        out.append(Finding(e.sym, e.when, check, sev, msg))

    def pair(b: Bands) -> str:
        return "%s/%s" % (money(settings, b[0]), money(settings, b[1]))

    def establish(st: State, e: Event) -> None:
        """Set the first reference: the opening print before 9:35, else the mean of eligible trades from 9:30, else prev_close."""
        if st.established:
            return
        day = e.when.date()
        if e.kind == "open" and SESSION_START <= e.when.time() < FIRST_REF_END and e.price is not None:
            st.ref, st.established, st.last_update = e.price, True, e.when
        elif e.when.time() >= FIRST_REF_END:
            first = [p for t, p in st.trades if t.date() == day and SESSION_START <= t.time() < FIRST_REF_END]
            if first:
                st.ref = mean(first)
            st.established, st.last_update = True, datetime.combine(day, FIRST_REF_END)

    def update(st: State, e: Event) -> None:
        """Pro-forma reference: mean of eligible trades in the trailing five minutes, applied at 1 percent or more after a 30 second hold."""
        if not st.established or st.limit_since is not None or st.last_update is None:
            return
        recent = [p for t, p in st.trades if t.date() == e.when.date() and SESSION_START <= t.time() < session_end(settings) and e.when - WINDOW < t <= e.when]
        if not recent or e.when - st.last_update < HOLD:
            return
        pro = mean(recent)
        if abs(pro - st.ref) * 100 >= st.ref:
            st.ref, st.last_update = pro, e.when

    def classify(st: State, e: Event, expected: Bands, check: str) -> None:
        assert e.lower is not None and e.upper is not None
        stated = (e.lower, e.upper)
        if stated == expected:
            if check != NIGHT:
                other = [(m, _alt(st, e, m)) for m in ("half_up", "half_even", "down", "inward") if m != settings.mode]
                diff = ["%s gives %s" % (m, pair(b)) for m, b in other if b != expected]
                if diff:
                    add(e, BANDS, "info", "rounding mode %s matters here (%s): %s" % (settings.mode, pair(expected), ", ".join(diff)))
            return
        msg = "stated %s, expected %s" % (pair(stated), pair(expected))
        if check == NIGHT:
            add(e, NIGHT, "error", "overnight band mismatch: " + msg)
            return
        tick = tick_for(settings, st.ref)
        mid_s, mid_e = (stated[0] + stated[1]) / 2, (expected[0] + expected[1]) / 2
        half_s, half_e = (stated[1] - stated[0]) / 2, (expected[1] - expected[0]) / 2
        if abs(mid_s - mid_e) > tick:
            add(e, REF, "error", "stated band implies reference %s, expected %s (%s)" % (money(settings, mid_s), money(settings, st.ref), msg))
        elif abs(half_s - half_e) > tick:
            add(e, PARAM, "error", "stated half-width %s, expected %s (%s)" % (money(settings, half_s), money(settings, half_e), msg))
        else:
            add(e, BANDS, "error", "band mismatch (rounding mode %s): %s" % (settings.mode, msg))

    def _alt(st: State, e: Event, mode: str) -> Bands:
        return regular_bands(with_mode(settings, mode), st.sym, st.ref, e.when.time())

    def limit_check(st: State, e: Event, b: Bands) -> None:
        assert e.bid is not None and e.ask is not None
        flagged = "non_executable" in e.flags
        if e.bid > b[1] and not flagged:
            add(e, STATE, "error", "bid %s is above the upper band %s and is not flagged non_executable" % (money(settings, e.bid), money(settings, b[1])))
        if e.ask < b[0] and not flagged:
            add(e, STATE, "error", "ask %s is below the lower band %s and is not flagged non_executable" % (money(settings, e.ask), money(settings, b[0])))
        limit = e.bid == b[1] or e.ask == b[0]
        if limit and "limit_state" not in e.flags:
            add(e, STATE, "warn", "quote at a band (bid %s, ask %s, bands %s) is not flagged limit_state" % (money(settings, e.bid), money(settings, e.ask), pair(b)))
        if limit and st.limit_since is None:
            st.limit_since = e.when
        elif not limit and st.limit_since is not None:
            lasted = e.when - st.limit_since
            if lasted > LIMIT_INFO:
                add(e, STATE, "info", "limit state lasted %d seconds from %s" % (lasted.total_seconds(), st.limit_since.time().isoformat()))
            st.limit_since = None

    def trade_check(e: Event, b: Bands) -> None:
        assert e.price is not None
        if any(f in EXEMPT for f in e.flags):
            return
        if e.price < b[0]:
            add(e, STATE, "error", "trade %s is below the lower band %s" % (money(settings, e.price), money(settings, b[0])))
        elif e.price > b[1]:
            add(e, STATE, "error", "trade %s is above the upper band %s" % (money(settings, e.price), money(settings, b[1])))

    def night_bands(st: State, e: Event, d: date) -> Optional[Bands]:
        if d in st.night:
            return st.night[d]
        snap = datetime.combine(d, settings.snapshot)
        cons = [p for t, p in st.trades if t.date() == d and t <= snap]
        close = [p for t, p in st.closes if t <= snap]
        if not cons or not close:
            add(e, NIGHT, "warn", "no official close or no eligible trade by the %s snapshot; overnight bands not checked" % snap.time().strftime("%H:%M"))
            st.night[d] = None
            return None
        raw_lower, raw_upper = raw_overnight_bands(st.sym, close[-1], cons[-1])
        upper = round_band(settings, raw_upper, False)
        note = ""
        if raw_lower < 0:
            if settings.negative_lower == "error":
                lower = round_band(settings, raw_lower, True)
                if lower == 0:
                    lower = ZERO
                shown = money(settings, lower) if lower < 0 else format(raw_lower.normalize(), "f")
                add(e, NIGHT, "error", "overnight lower band is negative (%s)" % shown)
            else:
                lower, note = ZERO, ", lower band floored at 0"
        else:
            lower = round_band(settings, raw_lower, True)
            if lower == 0:
                lower = ZERO
        add(e, NIGHT, "info", "overnight bands %s from close %s and consolidated %s at %s%s" % (
            pair((lower, upper)), money(settings, close[-1]), money(settings, cons[-1]), snap.time().strftime("%H:%M"), note))
        st.night[d] = (lower, upper)
        return st.night[d]

    def flush(name: str, st: State) -> None:
        """A limit state ends with its session; report it when it lasted more than 15 seconds up to the last event seen."""
        if st.limit_since is not None and st.last_seen is not None and st.last_seen - st.limit_since > LIMIT_INFO:
            out.append(Finding(name, st.last_seen, STATE, "info", "limit state still on after %d seconds at the end of the session" % (st.last_seen - st.limit_since).total_seconds()))
        st.limit_since = None

    for e in events:
        st = states[e.sym]
        where, d = session_of(e.when)
        if st.key != (where, d):
            flush(e.sym, st)
            st.key = (where, d)
        st.last_seen = e.when
        if e.kind == "close_official":
            assert e.price is not None
            st.closes.append((e.when, e.price))
            continue
        if where == "night" and d is not None:
            if not settings.overnight or d < OVERNIGHT_START or d.weekday() not in (6, 0, 1, 2, 3):
                if e.kind == "trade" and e.eligible and e.price is not None:
                    st.trades.append((e.when, e.price))
                continue
            nb = night_bands(st, e, d)
            if nb is not None:
                if e.kind == "band":
                    classify(st, e, nb, NIGHT)
                elif e.kind == "trade":
                    trade_check(e, nb)
                elif e.kind == "quote":
                    limit_check(st, e, nb)
            if e.kind == "trade" and e.eligible and e.price is not None:
                st.trades.append((e.when, e.price))
            continue
        if where != "day" or e.when.time() >= session_end(settings):
            if e.kind == "trade" and e.eligible and e.price is not None:
                st.trades.append((e.when, e.price))
            continue
        establish(st, e)
        if not st.announced.get("day"):
            st.announced["day"] = True
            pct = percent(st.sym)
            how = "lesser of 0.15 and 75 percent of the reference" if pct is None else "%s percent" % (pct * 100).normalize().to_eng_string()
            add(e, PARAM, "info", "tier %d, prev_close %s, width %s" % (st.sym.tier, money(settings, st.sym.prev_close), how))
        b = regular_bands(settings, st.sym, st.ref, e.when.time())
        if e.kind == "trade":
            trade_check(e, b)
            if e.eligible and e.price is not None:
                st.trades.append((e.when, e.price))
        elif e.kind == "quote":
            limit_check(st, e, b)
        elif e.kind == "band":
            classify(st, e, b, BANDS)
        update(st, e)
    for name in sorted(states):
        flush(name, states[name])
    return out
