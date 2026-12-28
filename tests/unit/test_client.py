"""Ordering guarantees of the Python SDK's event subscriptions."""

from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue
from threading import Event, Lock

from yantrastack.client import Runtime


def test_subscription_delivers_buffered_events_before_live_events() -> None:
    # A server may send events before it answers events.subscribe. Force a
    # subsequent event to arrive while the subscribing thread drains that buffer.
    draining = Event()
    release = Event()

    class PausedQueue(SimpleQueue):
        def put(self, item, *args, **kwargs):
            if item[1]["sequence"] == 1:
                draining.set()
                assert release.wait(5), "subscription drain was not released"
            super().put(item, *args, **kwargs)

    runtime = Runtime.__new__(Runtime)
    runtime._lock = Lock()
    runtime._listeners = {}
    runtime._early = {}
    runtime._events = PausedQueue()

    def event(sequence: int) -> dict:
        return {"method": "event", "params": {"stream": 1, "sequence": sequence}}

    def listener(message: dict) -> None:
        pass

    runtime._receive(event(1))
    attempting = Event()

    def receive_live() -> None:
        attempting.set()
        runtime._receive(event(2))

    with ThreadPoolExecutor(max_workers=2) as pool:
        subscribe = pool.submit(runtime._listen, 1, listener)
        try:
            assert draining.wait(5)
            live = pool.submit(receive_live)
            assert attempting.wait(5)
            # If the subscription lock is released prematurely, the new event
            # can enter the queue while the first is still paused.
            try:
                live.result(timeout=0.25)
            except TimeoutError:
                pass
        finally:
            release.set()
        subscribe.result(timeout=5)
        live.result(timeout=5)

    assert [runtime._events.get_nowait()[1]["sequence"] for _ in range(2)] == [1, 2]
