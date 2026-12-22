"""Repository hygiene guardrails: forbid private paths, channel IDs, business names, and runtime deps."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_PATTERNS = [
    re.compile(r"/" + "Users" + r"/" + "alex" + r"\b", re.I),
    re.compile("paper" + r"[-_]sop", re.I),
    re.compile("Fortune" + r"[-_]Squad", re.I),
    re.compile("signal" + "pass", re.I),
    re.compile("C0CBN" + "3XK51V"),
    re.compile("C0BQT" + "JWAV6H"),
    re.compile("U0BNUH" + "5BYMC"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
]


class TestRepoHygiene(unittest.TestCase):
    def test_zero_third_party_runtime_dependencies(self) -> None:
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("dependencies = []", pyproject)

    def test_no_private_identifiers_or_secrets(self) -> None:
        for path in REPO_ROOT.rglob("*"):
            if not path.is_file():
                continue
            if any(part in {".git", ".venv", "__pycache__"} for part in path.parts):
                continue
            if path.resolve() == Path(__file__).resolve():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pat in FORBIDDEN_PATTERNS:
                self.assertIsNone(pat.search(text), f"Forbidden literal in {path}: {pat.pattern}")


if __name__ == "__main__":
    unittest.main()
