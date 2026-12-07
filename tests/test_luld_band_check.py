import contextlib
import io
import os
import unittest
from datetime import time
from decimal import Decimal
from typing import Any, Dict, List

from luld_band_check.bands import regular_bands, width
from luld_band_check.checks import run
from luld_band_check.cli import main
from luld_band_check.model import InputError, Settings, Symbol, load_events, load_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = Decimal
DAY = "2026-12-07T"


def path(name: str) -> str:
    return os.path.join(ROOT, "samples", name)


def settings(mode: str = "half_up", early: Any = None, snapshot: str = "19:30", negative: str = "error", **syms: Any) -> Settings:
    base: Dict[str, Any] = {"tier": 1, "prev_close": "50.00", "leverage": 1, "etp": False}
    return load_settings({"symbols": {"AAA": dict(base, **syms)}, "rounding": {"mode": mode, "tick_ge_1": "0.01", "tick_lt_1": "0.0001"},
                          "early_close": early, "overnight": {"enabled": True, "consolidated_snapshot": snapshot, "negative_lower": negative}})


def sym(tier: int, prev: str, lev: int = 1, etp: bool = False) -> Symbol:
    return Symbol(tier, D(prev), lev, etp)


def text(*rows: str) -> str:
    return chr(10).join(rows) + chr(10)


def ev(t: str, kind: str, extra: str) -> str:
    return '{"t": "%s", "sym": "AAA", "type": "%s", %s}' % (t, kind, extra)


def lines(st: Settings, *rows: str) -> List[str]:
    return [f.line() for f in run(st, load_events(text(*rows), st))]


def errors(out: List[str]) -> List[str]:
    return [x for x in out if " error: " in x]


def band(t: str, lo: str, hi: str) -> str:
    return ev(DAY + t, "band", '"lower": "%s", "upper": "%s"' % (lo, hi))


def trade(t: str, price: str, extra: str = "") -> str:
    return ev(DAY + t, "trade", '"price": "%s"%s' % (price, extra))


def opening(t: str, price: str) -> str:
    return ev(DAY + t, "open", '"price": "%s"' % price)


def run_cli(*args: str) -> List[Any]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return [code, out.getvalue(), err.getvalue()]


class LuldBandCheckTests(unittest.TestCase):
    def pair(self, st: Settings, s: Symbol, ref: str, at: str) -> List[Decimal]:
        lo, hi = regular_bands(st, s, D(ref), time(int(at[:2]), int(at[3:])))
        return [lo, hi]

    def assertPair(self, got: List[Decimal], want: List[str]) -> None:
        self.assertEqual(got, [D(x) for x in want])

    def test_tier_parameters_and_leverage(self) -> None:
        st = settings()
        self.assertPair(self.pair(st, sym(1, "50.00"), "100", "10:00"), ["95.00", "105.00"])
        self.assertPair(self.pair(st, sym(2, "20.00"), "100", "10:00"), ["90.00", "110.00"])
        self.assertPair(self.pair(st, sym(2, "20.00", 2, True), "100", "10:00"), ["80.00", "120.00"])
        self.assertPair(self.pair(st, sym(1, "20.00", 2, True), "100", "10:00"), ["95.00", "105.00"])
        self.assertPair(self.pair(st, sym(1, "3.00"), "2.00", "10:00"), ["1.60", "2.40"])
        self.assertPair(self.pair(st, sym(1, "3.01"), "100", "10:00"), ["95.00", "105.00"])
        self.assertPair(self.pair(st, sym(1, "0.75"), "2.00", "10:00"), ["1.60", "2.40"])
        self.assertPair(self.pair(st, sym(2, "2.00", 3, True), "2.00", "10:00"), ["0.80", "3.20"])
        self.assertEqual(width(st, sym(2, "2.00", 3, False), D("2.00"), time(10, 0)), D("0.40"))

    def test_close_doubling_tier2_over_3_not_doubled(self) -> None:
        st = settings()
        self.assertPair(self.pair(st, sym(2, "20.00"), "20.00", "15:40"), ["18.00", "22.00"])
        self.assertPair(self.pair(st, sym(1, "50.00"), "50.00", "15:40"), ["45.00", "55.00"])
        self.assertPair(self.pair(st, sym(1, "50.00"), "50.00", "15:34"), ["47.50", "52.50"])
        self.assertPair(self.pair(st, sym(2, "2.00"), "2.00", "15:40"), ["1.20", "2.80"])
        early = settings(early="13:00")
        self.assertPair(self.pair(early, sym(1, "50.00"), "50.00", "12:40"), ["45.00", "55.00"])
        self.assertPair(self.pair(early, sym(1, "50.00"), "50.00", "12:34"), ["47.50", "52.50"])
        self.assertPair(self.pair(early, sym(1, "50.00"), "50.00", "15:40"), ["47.50", "52.50"])

    def test_no_opening_doubling(self) -> None:
        st = settings()
        for at in ("09:30", "09:31", "09:44", "09:45", "09:46"):
            self.assertPair(self.pair(st, sym(1, "50.00"), "50.00", at), ["47.50", "52.50"])
        out = lines(st, opening("09:31:00", "50.00"), band("09:31:05", "47.50", "52.50"), band("09:40:00", "45.00", "55.00"))
        self.assertEqual(len(errors(out)), 1)
        self.assertIn("09:40:00 parameter error: stated half-width 5.00, expected 2.50", out[-1])

    def test_sub_075_lesser_of_015_or_75pct(self) -> None:
        st = settings(prev_close="0.10")
        self.assertPair(self.pair(st, sym(1, "0.10"), "0.10", "10:00"), ["0.0250", "0.1750"])
        self.assertPair(self.pair(st, sym(1, "0.70"), "0.60", "10:00"), ["0.4500", "0.7500"])
        self.assertPair(self.pair(st, sym(1, "0.70"), "0.10", "15:40"), ["0.0000", "0.2500"])
        out = lines(st, opening("09:31:00", "0.1000"), band("09:31:05", "0.0250", "0.1750"))
        self.assertEqual(errors(out), [])
        self.assertIn("lesser of 0.15 and 75 percent of the reference", out[0])

    def test_one_percent_update_threshold(self) -> None:
        st = settings()
        old, new_up, new_down = ("47.50", "52.50"), ("47.98", "53.03"), ("47.03", "51.98")
        for price, stay, move in (("50.49", old, new_up), ("50.50", new_up, old), ("49.50", new_down, old)):
            self.assertEqual(errors(lines(st, opening("09:31:00", "50.00"), trade("10:00:00", price), band("10:00:10", *stay))), [])
            out = errors(lines(st, opening("09:31:00", "50.00"), trade("10:00:00", price), band("10:00:10", *move)))
            self.assertEqual(len(out), 1)
        self.assertEqual(errors(lines(st, opening("09:31:00", "50.00"), trade("10:00:00", "50.49"), band("10:00:10", *old))), [])
        out = errors(lines(st, opening("09:31:00", "50.00"), trade("10:00:00", "50.49"), band("10:00:10", *new_up)))
        self.assertIn("reference-price error: stated band implies reference 50.50, expected 50.00", out[0])

    def test_thirty_second_hold(self) -> None:
        st = settings()
        rows = [opening("09:31:00", "50.00"), trade("10:00:00", "51.00"), trade("10:00:20", "52.50"), band("10:00:25", "48.45", "53.55"),
                trade("10:00:30", "52.50"), band("10:00:40", "49.40", "54.60")]
        self.assertEqual(errors(lines(st, *rows)), [])
        wrong = rows[:3] + [band("10:00:25", "49.40", "54.60")]
        self.assertEqual(len(errors(lines(st, *wrong))), 1)

    def test_no_trades_keeps_reference(self) -> None:
        st = settings()
        rows = [opening("09:31:00", "50.00"), trade("09:40:00", "51.00"), band("10:00:00", "48.45", "53.55")]
        self.assertEqual(errors(lines(st, *rows)), [])
        quiet = [band("09:36:00", "47.50", "52.50"), trade("09:50:00", "50.20"), band("10:30:00", "47.50", "52.50")]
        self.assertEqual(errors(lines(st, *quiet)), [])
        first = [trade("09:32:00", "50.60"), trade("09:34:00", "50.80"), band("09:36:00", "48.17", "53.24")]
        self.assertEqual(errors(lines(st, *first)), [])
        premarket = [trade("09:29:00", "100.00"), opening("09:30:00", "50.00"),
                     ev(DAY + "09:30:30", "quote", '"bid": "49.90", "ask": "50.10"'), band("09:30:35", "47.50", "52.50")]
        self.assertEqual(errors(lines(st, *premarket)), [])

    def test_rounding_modes_at_half_cent(self) -> None:
        want = {"half_up": ["9.60", "10.61"], "half_even": ["9.60", "10.60"], "down": ["9.59", "10.60"], "inward": ["9.60", "10.60"]}
        for mode, pair in want.items():
            st = settings(mode=mode, prev_close="10.10")
            self.assertPair(self.pair(st, sym(1, "10.10"), "10.10", "10:00"), pair)
            out = lines(st, opening("09:31:00", "10.10"), band("09:31:05", pair[0], pair[1]))
            self.assertEqual(errors(out), [])
            self.assertTrue(any("bands-and-rounding info: rounding mode %s matters here" % mode in x for x in out))
            other = want["half_up" if mode != "half_up" else "down"]
            bad = lines(st, opening("09:31:00", "10.10"), band("09:31:05", other[0], other[1]))
            self.assertIn("bands-and-rounding error: band mismatch (rounding mode %s)" % mode, errors(bad)[0])

    def test_trade_outside_band_and_exempt_closing_print(self) -> None:
        st = settings()
        out = lines(st, opening("09:31:00", "50.00"), trade("09:40:00", "53.00", ', "eligible": false'), trade("09:41:00", "52.50", ', "eligible": false'),
                    trade("09:42:00", "47.49", ', "eligible": false'), trade("09:43:00", "53.00", ', "eligible": false, "flags": ["closing"]'),
                    trade("09:44:00", "47.00", ', "eligible": false, "flags": ["opening"]'))
        self.assertEqual(len(errors(out)), 2)
        self.assertIn("trade 53.00 is above the upper band 52.50", out[1])
        self.assertIn("trade 47.49 is below the lower band 47.50", out[2])
        quotes = lines(st, opening("09:31:00", "50.00"), ev(DAY + "09:40:00", "quote", '"bid": "52.51", "ask": "52.60"'),
                       ev(DAY + "09:41:00", "quote", '"bid": "52.51", "ask": "52.60", "flags": ["non_executable"]'),
                       ev(DAY + "09:42:00", "quote", '"bid": "47.00", "ask": "47.49"'), ev(DAY + "09:43:00", "quote", '"bid": "52.50", "ask": "52.60"'),
                       ev(DAY + "09:44:00", "quote", '"bid": "52.50", "ask": "52.60", "flags": ["limit_state"]'),
                       ev(DAY + "09:44:30", "quote", '"bid": "50.00", "ask": "50.10"'))
        self.assertEqual(len(errors(quotes)), 2)
        self.assertEqual(len([x for x in quotes if " warn: " in x]), 1)
        self.assertTrue(any("limit state lasted 90 seconds" in x for x in quotes))

    def night(self, snapshot: str, stated: str, trades: str = "") -> List[str]:
        st = settings(snapshot=snapshot)
        rows = [ev("2026-12-07T16:00:00", "close_official", '"price": "10.00"'), ev("2026-12-07T19:20:00", "trade", '"price": "10.40"'),
                ev("2026-12-07T19:35:00", "trade", '"price": "11.00"'), ev("2026-12-07T21:05:00", "band", stated)]
        return lines(st, *rows)

    def test_overnight_min_width_and_snapshot_time(self) -> None:
        out = self.night("19:30", '"lower": "7.00", "upper": "13.40"')
        self.assertEqual(errors(out), [])
        self.assertIn("overnight bands 7.00/13.40 from close 10.00 and consolidated 10.40 at 19:30", out[0])
        late = self.night("19:45", '"lower": "7.00", "upper": "13.40"')
        self.assertIn("overnight band mismatch: stated 7.00/13.40, expected 7.00/14.00", errors(late)[0])
        self.assertEqual(errors(self.night("19:45", '"lower": "7.00", "upper": "14.00"')), [])
        st = settings(prev_close="50.00")
        before = lines(st, ev("2026-11-29T16:00:00", "close_official", '"price": "10.00"'), ev("2026-11-29T19:20:00", "trade", '"price": "10.40"'),
                       ev("2026-11-29T21:05:00", "band", '"lower": "1.00", "upper": "2.00"'))
        friday = lines(st, ev("2026-12-11T16:00:00", "close_official", '"price": "10.00"'), ev("2026-12-11T19:20:00", "trade", '"price": "10.40"'),
                       ev("2026-12-11T21:05:00", "band", '"lower": "1.00", "upper": "2.00"'))
        self.assertEqual(before, [])
        self.assertEqual(friday, [])
        missing = lines(st, ev("2026-12-07T21:05:00", "band", '"lower": "1.00", "upper": "2.00"'))
        self.assertIn("overnight-and-check warn: no official close", missing[0])
        sunday_rows = [ev("2026-12-04T16:00:00", "close_official", '"price": "10.00"'),
                       ev("2026-12-06T19:20:00", "trade", '"price": "10.40"')]
        sunday_ok = lines(st, *sunday_rows, ev("2026-12-06T21:05:00", "band", '"lower": "7.00", "upper": "13.40"'))
        self.assertEqual(errors(sunday_ok), [])
        sunday_bad = lines(st, *sunday_rows, ev("2026-12-06T21:05:00", "band", '"lower": "1.00", "upper": "2.00"'))
        self.assertIn("overnight band mismatch: stated 1.00/2.00, expected 7.00/13.40", errors(sunday_bad)[0])

    def test_overnight_negative_lower_policy(self) -> None:
        rows = [ev("2026-12-07T16:00:00", "close_official", '"price": "0.50"'), ev("2026-12-07T19:20:00", "trade", '"price": "0.60"')]
        bad = lines(settings(negative="error"), *rows, ev("2026-12-07T21:05:00", "band", '"lower": "0.0000", "upper": "1.60"'))
        self.assertIn("overnight-and-check error: overnight lower band is negative (-0.5000)", bad[0])
        self.assertEqual(len(errors(bad)), 2)
        floor = lines(settings(negative="floor_zero"), *rows, ev("2026-12-07T21:05:00", "band", '"lower": "0.0000", "upper": "1.60"'))
        self.assertEqual(errors(floor), [])
        self.assertIn("overnight bands 0.0000/1.60 from close 0.5000 and consolidated 0.6000 at 19:30, lower band floored at 0", floor[0])

    def test_overnight_negative_lower_smaller_than_one_tick(self) -> None:
        rows = [ev("2026-12-07T16:00:00", "close_official", '"price": "0.99999"'),
                ev("2026-12-07T19:20:00", "trade", '"price": "0.99999"')]
        for mode, upper in (("half_up", "2.00"), ("half_even", "2.00"), ("down", "1.99"), ("inward", "1.99")):
            band_row = ev("2026-12-07T21:05:00", "band", '"lower": "0", "upper": "%s"' % upper)
            bad = lines(settings(mode=mode, negative="error"), *rows, band_row)
            self.assertIn("overnight-and-check error: overnight lower band is negative (-0.00001)", bad[0])
            self.assertEqual(len(errors(bad)), 1)
            self.assertIn("overnight bands 0.0000/%s" % upper, bad[1])
            floor = lines(settings(mode=mode, negative="floor_zero"), *rows, band_row)
            self.assertEqual(errors(floor), [])
            self.assertIn("overnight bands 0.0000/%s from close 1.0000 and consolidated 1.0000 at 19:30, lower band floored at 0" % upper, floor[0])

    def test_float_input_exit_2(self) -> None:
        code, out, err = run_cli("--settings", path("settings.json"), path("events_float.jsonl"))
        self.assertEqual([code, out], [2, ""])
        self.assertIn("a float literal is not allowed", err)
        with self.assertRaises(InputError):
            load_events(text(opening("09:31:00", "50.00").replace('"50.00"', "50.0")), settings())
        with self.assertRaises(InputError):
            load_events(text(opening("09:31:00", "50.00").replace('"50.00"', "50")), settings())
        with self.assertRaises(InputError):
            load_events(text(opening("09:31:00", "50.00"), opening("09:31:00", "50.00")), settings())
        self.assertEqual(run_cli("--bogus")[0], 2)
        self.assertEqual(run_cli("--settings", path("settings.json"), path("missing.jsonl"))[0], 2)

    def test_cli_clean_sample_exit_0(self) -> None:
        code, out, err = run_cli("--settings", path("settings.json"), path("events_clean.jsonl"))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertTrue(out.endswith("events: 18, errors: 0, warnings: 0" + chr(10)))
        self.assertTrue(all(32 <= ord(c) < 127 or c == chr(10) for c in out))

    def test_cli_bad_sample_exit_1(self) -> None:
        code, out, err = run_cli("--settings", path("settings.json"), path("events_bad.jsonl"))
        self.assertEqual([code, err], [1, ""])
        for check in ("parameter error", "reference-price error", "bands-and-rounding error", "trade-quote-state error", "trade-quote-state warn",
                      "overnight-and-check error"):
            self.assertIn(check, out)
        self.assertTrue(out.endswith("events: 22, errors: 6, warnings: 1" + chr(10)))


if __name__ == "__main__":
    unittest.main()
