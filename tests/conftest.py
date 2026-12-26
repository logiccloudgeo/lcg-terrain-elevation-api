from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.main import rate_limiters


@pytest.fixture(autouse=True)
def reset_rate_limits() -> Iterator[None]:
    for limiter in rate_limiters.values():
        limiter.reset()
    yield
