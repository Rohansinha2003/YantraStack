"""The nominal geometry of the Universal Robots arms agrees with itself: forwards, backwards, and in the robot's way of writing it."""

import math
import random
import sys

import pytest
from conftest import ROOT

sys.path.append(str(ROOT / "drivers/robotic-arms/universal-robots"))
import geometry as g


@pytest.mark.parametrize("model", g.MODELS)
def test_every_solution_reaches_the_target(model):
    arm, tool, dice = g.Arm(model), g.from_vector([0.01, -0.02, 0.15, 0.1, 0.2, -0.3]), random.Random(7)
    for _ in range(60):
        q = [dice.uniform(-math.pi, math.pi) for _ in range(6)]
        if abs(math.sin(q[4])) < 0.02:
            continue  # the fourth and the sixth axis turn about the same line
        target = arm.frames(q, tool)[-1]
        found = arm.solutions(target, tool)
        for s in found:
            (r, p) = arm.frames(s, tool)[-1]
            assert p == pytest.approx(target[1], abs=1e-9) and all(a == pytest.approx(b, abs=1e-9) for a, b in zip(r, target[0], strict=True))
        assert any(max(abs(math.remainder(a - b, 2 * math.pi)) for a, b in zip(s, q, strict=True)) < 1e-6 for s in found), "the way it stood is among them"


def test_known_poses():
    # Stretched out, all measurements add up along the negative x axis
    p = g.Arm("UR5e").frames([0] * 6)[6][1]
    assert p == pytest.approx((-0.425 - 0.3922, -0.1333 - 0.0996, 0.1625 - 0.0997), abs=1e-9)
    r, p = g.Arm("UR5e").frames([0, -math.pi / 2, -math.pi / 2, -math.pi / 2, math.pi / 2, 0])[6]
    assert p[0] > 0.4 and r[2][2] == pytest.approx(-1), "at rest the tool is in front and points down"


@pytest.mark.parametrize("v", [[0.1, 0.2, 0.3, 1.2, -2.0, 0.4], [0, 0, 0, math.pi, 0, 0], [0, 0, 0, 0, 0, 0], [1, 2, 3, 0, 0, 1e-7]])
def test_rotation_vectors(v):
    assert g.to_vector(g.from_vector(v)) == pytest.approx(v, abs=1e-9)
    w, x, y, z = g.quaternion(g.from_vector(v)[0])
    assert w >= 0 and math.hypot(w, x, y, z) == pytest.approx(1)


def test_distances_between_straight_pieces():
    assert g.apart(((0, 0, 0), (1, 0, 0)), ((0.5, -1, 0.2), (0.5, 1, 0.2))) == pytest.approx(0.2)
    assert g.apart(((0, 0, 0), (0, 0, 0)), ((1, 0, 0), (2, 0, 0))) == pytest.approx(1)
    assert g.apart(((0, 0, 0), (1, 0, 0)), ((3, 0, 0), (2, 0, 0))) == pytest.approx(1)
