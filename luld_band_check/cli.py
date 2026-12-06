import sys
from typing import List

from .checks import run
from .model import InputError, read_events, read_settings

USAGE = "error: expected --settings FILE EVENTS"


def main(argv: List[str]) -> int:
    if len(argv) != 3 or argv[0] != "--settings" or argv[1] == "" or argv[2] == "" or argv[1].startswith("--") or argv[2].startswith("--"):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        settings = read_settings(argv[1])
        events = read_events(argv[2], settings)
    except InputError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    found = run(settings, events)
    for f in found:
        print(f.line())
    errors = sum(1 for f in found if f.severity == "error")
    warns = sum(1 for f in found if f.severity == "warn")
    print("events: %d, errors: %d, warnings: %d" % (len(events), errors, warns))
    return 1 if errors else 0


def main_cli() -> int:
    return main(sys.argv[1:])
