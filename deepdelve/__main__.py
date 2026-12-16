import argparse
import os
import sys
import traceback

from . import __version__

NO_CURSES = """\
Deep Delve needs the curses module, which this Python doesn't have.

On Windows, install it with:

    pip install windows-curses

then run the game again with:  python -m deepdelve
"""


def load_curses():
    try:
        import curses
    except ImportError:
        print(NO_CURSES, file=sys.stderr)
        return None
    return curses


def selftest() -> int:
    """Check that the game and curses load, without opening a game screen."""
    if load_curses() is None:
        return 1
    from .game import Game
    from . import ui  # noqa: F401  (imports curses key constants)

    g = Game(seed=1)
    g.keys = 5
    g.descend()
    print(f"deepdelve {__version__} ok on {sys.platform}: "
          f"generated {g.level.width}x{g.level.height} map at depth {g.depth}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="deepdelve",
        description="Find 5 keys, take the stairs down, and see how deep you can get.",
    )
    parser.add_argument("--seed", type=int, help="seed for the dungeon generator")
    parser.add_argument("--daily", action="store_true",
                        help="play today's daily dungeon (same for everyone, UTC date)")
    parser.add_argument("--coop", action="store_true",
                        help="two players on one keyboard (skips the menu)")
    parser.add_argument("--chained", action="store_true",
                        help="chained co-op: two players, one keyboard, one life")
    parser.add_argument("--hardcore", action="store_true",
                        help="hardcore: start at 500m, drop 3 levels per staircase, one life")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.selftest:
        sys.exit(selftest())

    curses = load_curses()
    if curses is None:
        sys.exit(1)

    os.environ.setdefault("ESCDELAY", "25")
    from .ui import run

    try:
        curses.wrapper(run, args.seed, args.daily, args.coop, args.chained, args.hardcore)
    except Exception:
        # A double-clicked .exe closes its window on exit, so keep errors on screen.
        if getattr(sys, "frozen", False):
            traceback.print_exc()
            input("\nDeep Delve crashed. Press Enter to close.")
        raise


if __name__ == "__main__":
    main()
