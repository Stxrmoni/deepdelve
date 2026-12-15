import re
import unittest
from pathlib import Path

from deepdelve import __version__

ROOT = Path(__file__).resolve().parent.parent


class VersionTests(unittest.TestCase):
    def test_year_dot_update_scheme(self):
        # 26.1, 26.2, ... then 27.1: two-digit year, then the update number in that year
        self.assertRegex(__version__, r"^\d{2}\.[1-9]\d*$")

    def test_pyproject_matches(self):
        text = (ROOT / "pyproject.toml").read_text()
        self.assertEqual(re.search(r'^version = "([^"]+)"', text, re.M).group(1), __version__)


if __name__ == "__main__":
    unittest.main()
