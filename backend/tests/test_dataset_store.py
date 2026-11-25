from uuid import uuid4

import pytest

from app.core.dataset_store import DatasetStore
from app.core.security import SlidingWindowRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


REPORT = object()  # the store never inspects the report


class TestDatasetStore:
    def test_round_trip(self):
        store = DatasetStore(ttl_seconds=900, max_entries=4, clock=FakeClock())
        dataset_id = uuid4()
        store.put(dataset_id, REPORT)
        assert store.get(dataset_id).report is REPORT
        assert store.get(uuid4()) is None

    def test_expires_after_ttl(self):
        clock = FakeClock()
        store = DatasetStore(ttl_seconds=900, max_entries=4, clock=clock)
        dataset_id = uuid4()
        store.put(dataset_id, REPORT)
        clock.now += 900
        assert store.get(dataset_id) is None
        assert len(store) == 0

    def test_access_rolls_the_expiry_forward(self):
        clock = FakeClock()
        store = DatasetStore(ttl_seconds=900, max_entries=4, clock=clock)
        dataset_id = uuid4()
        store.put(dataset_id, REPORT)
        clock.now += 600
        assert store.get(dataset_id).expires_at == clock.now + 900
        clock.now += 600  # 1200s after upload, 600s after last access
        assert store.get(dataset_id) is not None

    def test_evicts_least_recently_used_at_capacity(self):
        store = DatasetStore(ttl_seconds=900, max_entries=2, clock=FakeClock())
        first, second, third = uuid4(), uuid4(), uuid4()
        store.put(first, REPORT)
        store.put(second, REPORT)
        store.get(first)  # second is now the least recently used
        store.put(third, REPORT)
        assert store.get(second) is None
        assert store.get(first) is not None and store.get(third) is not None


class TestRateLimiter:
    def test_blocks_after_limit_and_reports_retry_after(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60, clock=clock)
        assert limiter.hit("a") is None
        clock.now += 10
        assert limiter.hit("a") is None
        assert limiter.hit("a") == pytest.approx(50)
        assert limiter.hit("b") is None  # keys are independent

    def test_window_slides(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60, clock=clock)
        assert limiter.hit("a") is None
        clock.now += 60
        assert limiter.hit("a") is None
