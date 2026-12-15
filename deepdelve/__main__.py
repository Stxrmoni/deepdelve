import argparse
import curses
import os

from . import __version__


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="deepdelve",
        description="Find 5 keys, take the stairs down, and see how deep you can get.",
    )
    parser.add_argument("--seed", type=int, help="seed for the dungeon generator")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()

    os.environ.setdefault("ESCDELAY", "25")
    from .ui import run

    curses.wrapper(run, args.seed)


if __name__ == "__main__":
    main()
