"""Measurements of this computer must not show a value that nobody measured."""

from collections import namedtuple
from types import SimpleNamespace

import psutil
from yantra_api import mirror

Times = namedtuple("Times", "user system idle iowait guest")


def test_processor_load_is_the_share_of_time_that_was_used(monkeypatch):
    at, times = [100.0], [Times(10, 5, 100, 0, 0)]
    monkeypatch.setattr(mirror.time, "monotonic", lambda: at[0])
    monkeypatch.setattr(psutil, "cpu_times", lambda: times[0])
    meter = mirror.Processor()
    at[0], times[0] = 102.0, Times(16, 7, 108, 4, 3)  # 6 + 2 used, 8 + 4 idle or waiting; guest time is already in user time
    assert meter.percent() == 40.0
    at[0], times[0] = 102.1, Times(99, 99, 108, 4, 3)
    assert meter.percent() == 40.0, "a second person who asks at once gets the same value, not that of a tenth of a second"
    at[0] = 103.0
    times[0] = Times(16, 7, 108, 4, 3)
    assert meter.percent() == 40.0, "when no time was counted, the last value stays; a false zero would look idle"


def test_traffic_with_itself_is_not_network_traffic(monkeypatch, tmp_path):
    traffic = {"lo0": (900, 900), "lo": (800, 800), "en0": (10, 20), "utun3": (1, 2)}
    monkeypatch.setattr(psutil, "net_io_counters", lambda pernic: {n: SimpleNamespace(bytes_sent=s, bytes_recv=r) for n, (s, r) in traffic.items()})
    measured = mirror.host(tmp_path)
    assert (measured["network_sent_bytes"], measured["network_received_bytes"]) == (11, 22)
    assert 0 < measured["memory_used_bytes"] < measured["memory_total_bytes"] == psutil.virtual_memory().total
