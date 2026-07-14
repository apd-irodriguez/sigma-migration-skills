#!/usr/bin/env python3
"""Regression tests for source-derived arithmetic measure evaluation."""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "migrate-looker.py")

spec = importlib.util.spec_from_file_location("migrate_looker", SCRIPT)
migrate_looker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migrate_looker)


def rejected(expr):
    try:
        migrate_looker._safe_arithmetic(expr)
    except (SyntaxError, ValueError):
        return
    raise AssertionError(f"unsafe expression was accepted: {expr}")


def main():
    assert migrate_looker._safe_arithmetic("(12.5 + 2.5) / 3") == 5
    assert migrate_looker._safe_arithmetic("NullIf(10, 0) / 2") == 5
    assert migrate_looker._safe_arithmetic("NullIf(0, 0)") is None

    rejected("().__class__.__base__.__subclasses__()")
    rejected("__import__('os').system('echo unsafe')")
    rejected("[1][0]")
    rejected("2 ** 100")
    rejected("'not a number'")
    print("ALL PASS")


if __name__ == "__main__":
    main()
