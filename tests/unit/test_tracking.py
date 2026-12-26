"""Following objects: noise, crossing paths, moments out of sight."""

import numpy as np
import pytest
from yantra_ai.tracking import Tracker
from yantra_ai.vision import Detection


def seen(colour, *position):
    return Detection(colour, "block", np.array(position, float), (0.04, 0.04, 0.04), 0.0, 0.9, (0, 0, 10, 10))


def test_a_track_is_steadier_than_its_measurements():
    rng, tracker = np.random.default_rng(3), Tracker(noise_m=0.004)
    errors, raw, speeds = [], [], []
    for i in range(240):
        t = i / 30  # an ordinary camera
        truth = np.array([0.05 * t, -0.02 * t, 0.02])
        d = seen("red", *(truth + rng.normal(0, 0.004, 3)))
        tracks = tracker.update([d], t)
        if i > 60:
            errors.append(np.linalg.norm(tracks[0].position - truth))
            raw.append(np.linalg.norm(d.position - truth))
            speeds.append(tracks[0].velocity)
    assert np.mean(errors) < 0.75 * np.mean(raw), "smoother than a single measurement"
    assert np.mean(speeds, axis=0) == pytest.approx([0.05, -0.02, 0], abs=0.01)
    assert [t.id for t in tracks] == [1]


def test_an_unlucky_start_does_not_lead_to_a_second_number():
    for seed in range(60):
        rng, tracker = np.random.default_rng(seed), Tracker(noise_m=0.004)
        for i in range(60):
            tracker.update([seen("red", *(np.array([0.002 * i, 0, 0.02]) + rng.normal(0, 0.004, 3)))], i / 30)
        assert tracker.created == 1, seed


def test_two_objects_of_one_colour_keep_their_numbers_when_they_cross():
    tracker = Tracker()
    for i in range(41):
        t = i * 0.05
        a, b = seen("blue", -0.2 + 0.2 * t, 0.012, 0.02), seen("blue", 0.2 - 0.2 * t, -0.012, 0.02)
        tracks = tracker.update([a, b] if i % 2 else [b, a], t)  # the order of the measurements says nothing
    assert {t.id: round(float(t.position[0]), 1) for t in tracks} == ({1: -0.2, 2: 0.2} if tracks[0].velocity[0] < 0 else {1: 0.2, 2: -0.2})
    assert tracker.created == 2


def test_a_hidden_object_is_expected_and_found_again():
    tracker = Tracker()
    for i in range(20):
        tracks = tracker.update([seen("green", 0.1 * i * 0.1, 0, 0.02)], i * 0.1)
    hidden = tracker.update([], 2.6)[0]
    assert hidden.hidden_s == pytest.approx(0.7) and hidden.position[0] == pytest.approx(0.26, abs=0.02)
    again = tracker.update([seen("green", 0.27, 0.01, 0.02)], 2.8)
    assert [t.id for t in again] == [t.id for t in tracks] == [1] and again[0].hidden_s == 0
    assert tracker.update([], 6.0) == [], "forgotten after three seconds"
    tracker.update([seen("green", 0.27, 0.01, 0.02)], 6.1)
    assert tracker.update([seen("green", 0.27, 0.01, 0.02)], 6.2)[0].id == 2


def test_a_single_wrong_measurement_is_not_believed():
    tracker = Tracker()
    for i in range(10):
        found = [seen("red", 0, 0, 0.02)] + ([seen("red", 0.3, 0.3, 0.02)] if i == 5 else [])
        assert [t.id for t in tracker.update(found, i * 0.1)] in ([], [1])


def test_a_clock_that_goes_back_starts_over():
    tracker = Tracker()
    for t in (5.0, 5.1):
        tracker.update([seen("red", 0, 0, 0.02)], t)
    assert tracker.update([seen("red", 0.1, 0, 0.02)], 0.0) == []
    assert tracker.update([seen("red", 0.1, 0, 0.02)], 0.1)[0].position[0] == pytest.approx(0.1)
