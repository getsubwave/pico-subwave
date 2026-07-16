import json
import os
import sys

import pytest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

# src/ must precede stdlib so `import config` / `import net` resolve to ours.
if SRC not in sys.path:
    sys.path.insert(0, SRC)


def load_fixture(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return json.load(f)


@pytest.fixture
def now_playing_data():
    """Live capture from radio.klair.co, 2026-07-16."""
    return load_fixture("now-playing.json")


@pytest.fixture
def state_data():
    """Live capture from radio.klair.co, 2026-07-16."""
    return load_fixture("state.json")
