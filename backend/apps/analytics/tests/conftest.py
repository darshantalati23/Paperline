from django.core.cache import cache
import pytest

from apps.attempts.tests.fixtures import admin, alice, bob, clk, fast_password_hashing  # noqa: F401  (shared fixtures)


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()
