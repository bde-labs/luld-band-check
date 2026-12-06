"""Load and validate the settings and the event stream. Every problem raises InputError (exit 2). No floats."""
import json
from datetime import date, datetime, time
from decimal import Decimal, getcontext
from typing import Any, Dict, List, Optional, Tuple

getcontext().prec = 60
DIGITS = "0123456789"
MODES = ("half_up", "half_even", "down", "inward")
TYPES = ("trade", "quote", "band", "open", "close_official")
SNAPSHOTS = ("19:30", "19:45")
NEGATIVE = ("error", "floor_zero")
MAX_BYTES = 1000000
MAX_EVENTS = 20000
MAX_SYMBOLS = 50


class InputError(Exception):
    pass


class Symbol:
    def __init__(self, tier: int, prev_close: Decimal, leverage: int, etp: bool) -> None:
        self.tier, self.prev_close, self.leverage, self.etp = tier, prev_close, leverage, etp


class Settings:
    def __init__(self, symbols: Dict[str, Symbol], mode: str, tick_ge_1: Decimal, tick_lt_1: Decimal, early_close: Optional[time],
                 overnight: bool, snapshot: time, negative_lower: str) -> None:
        self.symbols, self.mode, self.tick_ge_1, self.tick_lt_1 = symbols, mode, tick_ge_1, tick_lt_1
        self.early_close, self.overnight, self.snapshot, self.negative_lower = early_close, overnight, snapshot, negative_lower


class Event:
    def __init__(self, line: int, when: datetime, sym: str, kind: str, price: Optional[Decimal], bid: Optional[Decimal], ask: Optional[Decimal],
                 lower: Optional[Decimal], upper: Optional[Decimal], eligible: bool, flags: List[str], text: str) -> None:
        self.line, self.when, self.sym, self.kind, self.price = line, when, sym, kind, price
        self.bid, self.ask, self.lower, self.upper, self.eligible, self.flags, self.text = bid, ask, lower, upper, eligible, flags, text


def _obj(v: Any, keys: Tuple[str, ...], where: str, optional: Tuple[str, ...] = ()) -> Dict[str, Any]:
    if not isinstance(v, dict) or any(k not in v for k in keys) or any(k not in keys + optional for k in v):
        raise InputError("%s must be an object with the keys %s" % (where, ", ".join(keys + optional)))
    return v


def _dec(v: Any, where: str, positive: bool = True) -> Decimal:
    if not isinstance(v, str) or not 0 < len(v) <= 20 or v.count(".") > 1 or v[0] == "." or v[-1] == "." or any(c not in DIGITS + "." for c in v):
        raise InputError("%s must be an unsigned decimal string" % where)
    d = Decimal(v)
    if positive and d <= 0:
        raise InputError("%s must be above 0" % where)
    return d


def _int(v: Any, where: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise InputError("%s must be an integer from %d to %d" % (where, low, high))
    return v


def _bool(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise InputError("%s must be true or false" % where)
    return v


def _hhmm(v: Any, where: str) -> time:
    if not isinstance(v, str) or len(v) != 5 or v[2] != ":" or any(c not in DIGITS for c in v[:2] + v[3:]):
        raise InputError("%s must be a time like 13:00" % where)
    try:
        return time(int(v[:2]), int(v[3:]))
    except ValueError:
        raise InputError("%s must be a real time" % where)


def _stamp(v: Any, where: str) -> datetime:
    if not isinstance(v, str) or len(v) != 19 or v[4] != "-" or v[7] != "-" or v[10] != "T" or v[13] != ":" or v[16] != ":":
        raise InputError("%s must be a time like 2026-12-07T10:31:05" % where)
    if any(c not in DIGITS for c in v[:4] + v[5:7] + v[8:10] + v[11:13] + v[14:16] + v[17:]):
        raise InputError("%s must be a time like 2026-12-07T10:31:05" % where)
    try:
        return datetime(int(v[:4]), int(v[5:7]), int(v[8:10]), int(v[11:13]), int(v[14:16]), int(v[17:]))
    except ValueError:
        raise InputError("%s must be a real time" % where)


def load_settings(data: Any) -> Settings:
    o = _obj(data, ("symbols", "rounding", "early_close", "overnight"), "settings")
    syms = o["symbols"]
    if not isinstance(syms, dict) or not 1 <= len(syms) <= MAX_SYMBOLS:
        raise InputError("symbols must be an object of 1 to %d symbols" % MAX_SYMBOLS)
    out: Dict[str, Symbol] = {}
    for name in sorted(syms):
        if not 1 <= len(name) <= 8 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for c in name):
            raise InputError("symbol %s must be 1 to 8 capital letters" % name[:20])
        s = _obj(syms[name], ("tier", "prev_close", "leverage", "etp"), "symbol " + name)
        out[name] = Symbol(_int(s["tier"], name + ".tier", 1, 2), _dec(s["prev_close"], name + ".prev_close"),
                           _int(s["leverage"], name + ".leverage", 1, 3), _bool(s["etp"], name + ".etp"))
    r = _obj(o["rounding"], ("mode", "tick_ge_1", "tick_lt_1"), "rounding")
    if r["mode"] not in MODES:
        raise InputError("rounding.mode must be one of %s" % ", ".join(MODES))
    ov = _obj(o["overnight"], ("enabled", "consolidated_snapshot", "negative_lower"), "overnight")
    if ov["consolidated_snapshot"] not in SNAPSHOTS:
        raise InputError("overnight.consolidated_snapshot must be one of %s" % ", ".join(SNAPSHOTS))
    if ov["negative_lower"] not in NEGATIVE:
        raise InputError("overnight.negative_lower must be one of %s" % ", ".join(NEGATIVE))
    return Settings(out, r["mode"], _dec(r["tick_ge_1"], "rounding.tick_ge_1"), _dec(r["tick_lt_1"], "rounding.tick_lt_1"),
                    None if o["early_close"] is None else _hhmm(o["early_close"], "early_close"), _bool(ov["enabled"], "overnight.enabled"),
                    _hhmm(ov["consolidated_snapshot"], "overnight.consolidated_snapshot"), ov["negative_lower"])


def _event(n: int, raw: str, settings: Settings) -> Event:
    where = "line %d" % n
    try:
        v = json.loads(raw, parse_float=_no_float, parse_constant=_no_float)
    except InputError:
        raise InputError("%s: a float literal is not allowed; use a decimal string" % where)
    except (ValueError, RecursionError):
        raise InputError("%s: invalid JSON" % where)
    if not isinstance(v, dict) or v.get("type") not in TYPES:
        raise InputError("%s: needs a type of %s" % (where, ", ".join(TYPES)))
    kind = v["type"]
    keys = {"trade": ("price",), "quote": ("bid", "ask"), "band": ("lower", "upper"), "open": ("price",), "close_official": ("price",)}[kind]
    opt = ("eligible", "flags") if kind == "trade" else (("flags",) if kind == "quote" else ())
    o = _obj(v, ("t", "sym", "type") + keys, where, opt)
    sym = o["sym"]
    if not isinstance(sym, str) or sym not in settings.symbols:
        raise InputError("%s: sym is not in the settings" % where)
    num = {k: _dec(o[k], "%s: %s" % (where, k), False) for k in keys}
    flags = o.get("flags", [])
    if not isinstance(flags, list) or len(flags) > 8 or any(not isinstance(f, str) or not 1 <= len(f) <= 24 for f in flags):
        raise InputError("%s: flags must be a list of up to 8 short strings" % where)
    elig = _bool(o["eligible"], where + ": eligible") if "eligible" in o else True
    return Event(n, _stamp(o["t"], where + ": t"), sym, kind, num.get("price"), num.get("bid"), num.get("ask"), num.get("lower"), num.get("upper"),
                 elig, flags, raw)


def load_events(text: str, settings: Settings) -> List[Event]:
    if text == "":
        raise InputError("no events")
    if not text.endswith(chr(10)):
        raise InputError("the events file must end with a newline")
    lines = text[:-1].split(chr(10))
    if len(lines) > MAX_EVENTS:
        raise InputError("more than %d events" % MAX_EVENTS)
    events = [_event(i, ln, settings) for i, ln in enumerate(lines, 1)]
    last: Dict[str, datetime] = {}
    for e in events:
        if e.sym in last and e.when <= last[e.sym]:
            raise InputError("line %d: times for %s must be strictly increasing" % (e.line, e.sym))
        last[e.sym] = e.when
    dates: Dict[str, date] = {}
    for e in events:
        if time(9, 30) <= e.when.time() < time(16, 0):
            if dates.setdefault(e.sym, e.when.date()) != e.when.date():
                raise InputError("line %d: %s has regular-session events on more than one date" % (e.line, e.sym))
    return events


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _read(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        raise InputError("cannot read file")
    if len(raw) > MAX_BYTES:
        raise InputError("larger than %d bytes" % MAX_BYTES)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")


def read_settings(path: str) -> Settings:
    try:
        return load_settings(json.loads(_read(path), parse_float=_no_float, parse_constant=_no_float))
    except InputError as exc:
        raise InputError("%s: %s" % (path, exc))
    except (ValueError, RecursionError):
        raise InputError("%s: invalid JSON" % path)


def read_events(path: str, settings: Settings) -> List[Event]:
    try:
        return load_events(_read(path), settings)
    except InputError as exc:
        raise InputError("%s: %s" % (path, exc))
