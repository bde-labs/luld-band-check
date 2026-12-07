# luld-band-check

Recheck US equity Limit Up-Limit Down bands from local settings and events.

[![Checks](https://github.com/bde-labs/luld-band-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/luld-band-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing. Pass a file on your machine.
uvx --from git+https://github.com/bde-labs/luld-band-check luld-band-check --settings path/to/settings.json path/to/events.jsonl

# Or install as a CLI command, then pass a local file
pipx install git+https://github.com/bde-labs/luld-band-check
luld-band-check --settings path/to/settings.json path/to/events.jsonl

# Or clone the repository and run the module
git clone https://github.com/bde-labs/luld-band-check.git && cd luld-band-check
python3 -B -m luld_band_check --settings samples/settings.json samples/events_clean.jsonl
```

A clean run of the bundled sample prints:

```
BBB 2026-12-07T09:30:30 parameter info: tier 2, prev_close 20.00, width 10 percent
AAA 2026-12-07T09:31:00 parameter info: tier 1, prev_close 50.00, width 5 percent
CCC 2026-12-07T09:32:00 parameter info: tier 1, prev_close 0.1000, width lesser of 0.15 and 75 percent of the reference
DDD 2026-12-07T09:33:00 parameter info: tier 1, prev_close 10.10, width 5 percent
DDD 2026-12-07T09:33:05 bands-and-rounding info: rounding mode half_up matters here (9.60/10.61): half_even gives 9.60/10.60, down gives 9.59/10.60, inward gives 9.60/10.60
CCC 2026-12-07T10:00:20 trade-quote-state info: limit state lasted 20 seconds from 10:00:00
AAA 2026-12-07T21:05:00 overnight-and-check info: overnight bands 40.08/60.48 from close 50.10 and consolidated 50.40 at 19:30
events: 18, errors: 0, warnings: 0
```

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/luld-band-check/issues) or start a [discussion](https://github.com/bde-labs/luld-band-check/discussions). Run `bash check` from the repository root to verify all tests offline.

An engineering checker and teaching aid for US equity Limit Up-Limit Down (LULD) bands, run on made-up symbols and prices. It gives no trading signals or advice and holds no vendor or SIP data. Standard library only, Python 3.9, offline, no floats.

    python3 -B -m luld_band_check --settings SETTINGS.json EVENTS.jsonl
    bash check

One line per finding, `<sym> <t> <check-id> <severity>: <message>`, then `events: N, errors: X, warnings: W`. Exit 1 on any `error`, 0 otherwise, 2 on malformed input, a float literal or out-of-order times. Prices are decimal strings and times are Eastern. The settings file declares each symbol (tier, previous close, leverage, ETP flag), the rounding policy (the plan text gives no rounding rule), an optional early close and the overnight options.

## Checks

1. `parameter` (Appendix A): the percentage is picked once from `prev_close`. Tier 1 is 5% above $3.00 and 20% from $0.75 to $3.00. Tier 2 is 10% above $3.00 and 20% from $0.75 to $3.00, times the leverage for a leveraged ETP. Below $0.75 the width is the lesser of $0.15 and 75% of the reference price. Bands double only in the last 25 minutes of the session (3:35 to 4:00 p.m., or before `early_close`), for Tier 1 and for Tier 2 with `prev_close` of $3.00 or less. Never at the open. A stated band whose half-width is wrong is a `parameter` error.
2. `reference-price` (Section V): the first reference is the opening print before 9:35, else the mean of eligible trades from 9:30 to 9:35, else `prev_close`. The pro-forma reference is the mean of eligible trades in the trailing five minutes, evaluated after each event. It replaces the reference only when it moves 1% or more, only 30 seconds or more after the last update, never in a limit state, and never when there are no eligible trades. A stated band whose midpoint implies another reference is a `reference-price` error.
3. `bands-and-rounding`: bands are the reference minus and plus the width, rounded to the declared tick (`tick_ge_1` from $1.00, else `tick_lt_1`) by `half_up`, `half_even`, `down` or `inward` (lower up, upper down). A stated band that differs only by rounding is an `error`; an `info` line names the modes that would give a different cent.
4. `trade-quote-state` (Section VI): a non-exempt trade below the lower or above the upper band is an `error` (flags `opening`, `reopening` and `closing` are exempt). A bid above the upper band or an offer below the lower band without the `non_executable` flag is an `error`. A bid at the upper band or an offer at the lower band without the `limit_state` flag is a `warn`. A limit state of more than 15 seconds is an `info`.
5. `overnight-and-check` (Section VIII; the overnight framework is the 27th Amendment and Amendment 29 moved the snapshot): from Dec 6, 2026, 9:00 p.m. to 4:00 a.m. ET, sessions starting Sunday to Thursday. Lower = min(official close, consolidated price at the snapshot) minus the larger of 20% (times the leverage for an ETP) of it and the floor ($1.00 if the close is under $1.00, else $3.00); upper uses the larger price. The snapshot is 19:30 or 19:45 on the session date. A negative lower band is an `error` or is floored at 0, as `negative_lower` says.

Regular-session events are those from 9:30:00 to 15:59:59 (and before `early_close`); events of one symbol must be strictly increasing in time and its regular-session events must fall on one date. Not modelled: trading pauses and reopening auctions, market-wide circuit breakers, clearly erroneous rules, Tier 1 ETP list upkeep and Rule 612 ticks.
