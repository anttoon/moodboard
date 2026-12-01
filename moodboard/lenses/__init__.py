"""Lenses: opinions about a board that are dated, quoted and never gate.

The gate asks *did you meet the bar*. A lens asks *is this any good*, and it is
allowed to be wrong, old, or against the house style — so it runs outside the
exit code and outside the format.

    from lenses import registry, runner

    spec = registry.resolve("tells@2026.11", ["./lenses"])
    result = runner.run(spec, board_text)
    print(result.state, result.detail)
"""

from .contract import FORMAT, Finding, LensError, Result, Spec, split_address
from .registry import BUILTIN_STUB, discover, load_pack, resolve
from .runner import accept, quoted, run, run_all

__all__ = [
    "BUILTIN_STUB",
    "FORMAT",
    "Finding",
    "LensError",
    "Result",
    "Spec",
    "accept",
    "discover",
    "load_pack",
    "quoted",
    "resolve",
    "run",
    "run_all",
    "split_address",
]
