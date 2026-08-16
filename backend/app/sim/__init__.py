"""Simulation core: charges, matching engine, accounting.

See PAPER_TRADING.md at the repo root for the full design. Built bottom-up:
the cost model first, because every downstream number inherits its errors.
"""
