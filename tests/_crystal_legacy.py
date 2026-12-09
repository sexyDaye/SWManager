"""2026-11-18: crystals are never spent by default (swmanager.crystal_policy).

The purchase-flow modules below still guard the "re-enabled" route: if a user
ever writes ``"crystal_spending_enabled": true`` in manager-config.json, every
safety check (price/product verification, baseline, no double buy, balance
floor, Ameria/Trial/World Boss detours) must still hold. Those modules import
``setUpModule``/``tearDownModule`` from here so their tests run with the policy
explicitly re-allowed. The policy-off behaviour itself is covered by
tests/test_crystal_policy_20261118.py.
"""
from unittest.mock import patch

_patchers = []


def setUpModule():
    patcher = patch('swmanager.crystal_policy.allowed', lambda cfg: True)
    patcher.start()
    _patchers.append(patcher)


def tearDownModule():
    while _patchers:
        _patchers.pop().stop()
