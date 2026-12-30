"""Opt-in pytest plugin for parallel CI. Keep module fixtures on a single runner."""
from collections import Counter

import pytest


def pytest_addoption(parser):
    parser.addoption("--ci-shard", metavar="INDEX/TOTAL", help="Run one 1-based CI partition")


def partition(paths, total):
    counts = Counter(paths)
    loads = [0] * total
    owners = {}
    # Largest files first. Stable tie breaks give every runner the same assignment.
    for path in sorted(counts, key=lambda p: (-counts[p], p)):
        slot = loads.index(min(loads))
        owners[path] = slot + 1
        loads[slot] += counts[path]
    return owners


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    value = config.getoption("--ci-shard")
    if value is None:
        return
    try:
        index, total = map(int, value.split("/"))
        if not 1 <= index <= total <= 32:
            raise ValueError
    except ValueError:
        raise pytest.UsageError("Expected --ci-shard INDEX/TOTAL with 1 <= INDEX <= TOTAL <= 32") from None
    owners = partition((item.path for item in items), total)
    selected, rest = [], []
    for item in items:
        (selected if owners[item.path] == index else rest).append(item)
    config.hook.pytest_deselected(items=rest)
    items[:] = selected
