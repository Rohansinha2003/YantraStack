"""The model registry: only known, undamaged files run, and results are measured."""

import hashlib
import json
import shutil

import numpy as np
import pytest
from conftest import ROOT, raises
from yantra_ai.classify import classify, crop
from yantra_ai.models import Registry, devices, pack
from yantra_ai.vision import Detection
from yantrastack import packaging

SHAPES = ROOT / "ai/model-registry/shapes/1.0.0"


@pytest.fixture
def registry(tmp_path):
    packaging.create_key("developer", tmp_path)
    return Registry(tmp_path)


@pytest.fixture
def changed(tmp_path):
    """A copy of the model with other details in model.json."""
    def make(**changes):
        folder = tmp_path / "work"
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(SHAPES, folder)
        about = json.loads((folder / "model.json").read_text()) | changes
        (folder / "model.json").write_text(json.dumps(about))
        return folder
    return make


def test_the_bundled_model_is_described_truthfully(registry):
    about = registry.get("shapes").to_json()
    assert about["source"] == "bundled" and about["training"]["simulated"] is True
    assert hashlib.sha256((SHAPES / "model.onnx").read_bytes()).hexdigest() == about["sha256"]
    for result in ("on_new_random_pictures", "on_the_simulated_work_cell"):
        table = np.array(about["measured"][result]["confusion"])
        assert about["measured"][result]["accuracy"] == pytest.approx(np.trace(table) / table.sum(), abs=1e-4)
        assert f"{about['measured'][result]['accuracy']:.1%}" in (SHAPES / "MODEL_CARD.md").read_text()


def test_it_tells_shapes_apart(registry):
    """Simple drawings: a square, a long rectangle and a disc on a plain table."""
    import cv2
    picture = np.full((200, 300, 3), 170, np.uint8)
    cv2.rectangle(picture, (30, 80), (56, 106), (40, 40, 200), -1)
    cv2.rectangle(picture, (120, 80), (142, 132), (40, 40, 200), -1)
    cv2.circle(picture, (240, 100), 14, (40, 160, 60), -1)
    boxes = [(30, 80, 27, 27), (120, 80, 23, 53), (226, 86, 29, 29)]
    found = [Detection("red", "?", np.zeros(3), (0, 0, 0), 0, 1, b) for b in boxes]
    model = registry.load("shapes")
    answers = classify(model, picture, found)
    assert [a[0] for a in answers] == ["block", "box", "cylinder"], answers
    assert all(0.4 < a[1] <= 1 for a in answers) and classify(model, picture, []) == []
    assert crop(picture, (0, 0, 20, 20)).shape == (3, 32, 32), "an object at the edge"


def test_wrong_input_is_refused(registry):
    model = registry.load("shapes")
    with raises("INVALID_INPUT"):
        model.run(np.zeros((1, 3, 16, 16), np.float32))
    with raises("INVALID_INPUT"):
        model.run(np.zeros((1, 3, 32, 32)))
    with raises("NOT_SUPPORTED"):
        registry.load("shapes", device="quantum")
    with raises("UNKNOWN_MODEL"):
        registry.get("unicorns")


def test_speed_is_measured_here(registry):
    result = registry.load("shapes").benchmark(50)
    assert result["runs"] == 50 and 0 < result["median_ms"] <= result["p95_ms"] < 100 and result["provider"] == "CPUExecutionProvider"
    if devices()["gpu"]:
        assert registry.load("shapes", device="gpu").benchmark(20)["provider"] == devices()["gpu_provider"]
    else:
        with raises("NO_GPU"):
            registry.load("shapes", device="gpu").benchmark(20)


def test_models_are_added_from_signed_packages(registry, changed, tmp_path):
    package = pack(changed(version="1.1.0"), tmp_path / "shapes.ymodel", packaging.load_key("developer", tmp_path))
    entry = registry.add(package)
    assert (entry.version, entry.source, entry.signed_by) == ("1.1.0", "added", "developer")
    assert registry.get("shapes").version == "1.1.0" and registry.get("shapes", "1.0.0").source == "bundled"
    registry.remove("shapes", "1.1.0")
    assert registry.get("shapes").version == "1.0.0"
    with raises("NOT_SUPPORTED"):
        registry.remove("shapes", "1.0.0")


@pytest.mark.parametrize("changes, code", [({"sha256": "0" * 64}, "INVALID_MODEL"), ({"file": "../../evil.onnx"}, "INVALID_MODEL"), ({"task": "drive"}, "INVALID_MODEL"), ({"schema": "x"}, "INVALID_MODEL")])
def test_packages_that_do_not_fit_their_description(registry, changed, tmp_path, changes, code):
    folder = changed(version="2.0.0")
    about = json.loads((folder / "model.json").read_text()) | changes
    contents = {"model.json": json.dumps(about).encode(), "model.onnx": (folder / "model.onnx").read_bytes()}
    with raises(code):
        registry.add(packaging.pack("shapes", "2.0.0", contents, tmp_path / "bad.ymodel", packaging.load_key("developer", tmp_path)))
    assert registry.get("shapes").version == "1.0.0"


def test_unsigned_and_altered_models_do_not_run(registry, changed, tmp_path):
    with raises("UNSIGNED_PACKAGE"):
        registry.add(pack(changed(version="3.0.0"), tmp_path / "unsigned.ymodel"))
    entry = registry.add(pack(changed(version="3.0.0"), tmp_path / "signed.ymodel", packaging.load_key("developer", tmp_path)))
    (entry.folder / "model.onnx").write_bytes(b"something else")
    with raises("DAMAGED_MODEL"):
        registry.load("shapes", "3.0.0").run(np.zeros((1, 3, 32, 32), np.float32))
    not_a_model = b"hello"
    folder = changed(version="4.0.0", sha256=hashlib.sha256(not_a_model).hexdigest())
    (folder / "model.onnx").write_bytes(not_a_model)
    registry.add(pack(folder, tmp_path / "broken.ymodel", packaging.load_key("developer", tmp_path)))
    with raises("INVALID_MODEL"):
        registry.load("shapes", "4.0.0").run(np.zeros((1, 3, 32, 32), np.float32))
