from linkbot.services.throttle import Throttle


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_limit_within_window():
    clock = Clock()
    throttle = Throttle(limit=2, window=10, clock=clock)
    assert throttle.allow(1)
    assert throttle.allow(1)
    assert not throttle.allow(1)
    assert throttle.allow(2)


def test_window_slides():
    clock = Clock()
    throttle = Throttle(limit=1, window=10, clock=clock)
    assert throttle.allow(1)
    clock.now = 9.9
    assert not throttle.allow(1)
    clock.now = 10
    assert throttle.allow(1)


def test_zero_limit_disables_throttling():
    throttle = Throttle(limit=0, window=10)
    assert all(throttle.allow(1) for _ in range(100))


def test_prune_forgets_idle_users():
    clock = Clock()
    throttle = Throttle(limit=1, window=5, clock=clock)
    throttle.allow(1)
    throttle.allow(2)
    clock.now = 3
    throttle.allow(3)
    clock.now = 6
    assert throttle.prune() == 2
    assert throttle.prune() == 0
    assert not throttle.allow(3)
