"""Smoke test: proves the package imports and the entry point runs.

A "smoke test" checks only that the basics work (the name comes from hardware:
power it on and see whether smoke comes out). Real financial tests, with
hand-calculated expected values, start in Phase 1 and 2.
"""

import pytest

import marketlens


def test_main_prints_greeting(capsys: pytest.CaptureFixture[str]) -> None:
    marketlens.main()
    captured = capsys.readouterr()
    assert captured.out == "Hello from marketlens!\n"
