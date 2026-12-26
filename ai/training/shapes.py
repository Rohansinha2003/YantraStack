"""Trains the shape classifier. scripts/train-shapes.sh runs the steps in order.

    generate  draws random objects with the simulator and cuts out each one     (.venv)
    train     fits a small network and writes it as an ONNX file                (.tools/train-venv, PyTorch)
    evaluate  measures it on objects it has not seen, and writes model.json     (.venv)

All pictures come from the simulator. The results say nothing about real cameras.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

LABELS = ["block", "box", "cylinder", "other"]
OBJECTS, PATCHES = 12, 10


def scene_xml() -> str:
    objects = "".join(f'<body name="o{i}" mocap="true"><geom name="o{i}" type="box" size="0.02 0.02 0.02"/></body>' for i in range(OBJECTS))
    patches = "".join(f'<body name="p{i}" mocap="true"><geom name="p{i}" type="box" size="0.1 0.1 0.0002"/></body>' for i in range(PATCHES))
    return f"""<mujoco><visual><global offwidth="640" offheight="480"/><quality shadowsize="2048"/></visual><worldbody>
      <light name="a" pos="0 0 1.6" dir="0 0 -1" castshadow="true"/><light name="b" pos="0.8 -0.6 1.2" dir="-0.5 0.4 -0.8" castshadow="true"/>
      <geom name="table" type="box" size="0.6 0.5 0.01" pos="0 0 -0.01"/><camera name="top" pos="0 0 1" fovy="45"/>{objects}{patches}</worldbody></mujoco>"""


def paint(rng: np.random.Generator) -> np.ndarray:
    """Any colour, and every second time a strong one like those of the blocks in the work cell."""
    colour = rng.uniform(0.05, 1, 3)
    if rng.random() < 0.5:
        colour = rng.permutation([rng.uniform(0.6, 1), rng.uniform(0.05, 0.6), rng.uniform(0.05, 0.2)])
    return np.asarray(colour)


def generate(out: Path, seed: int, pictures: int) -> None:
    import mujoco
    from yantra_ai.classify import crop

    rng = np.random.default_rng(seed)
    m = mujoco.MjModel.from_xml_string(scene_xml())
    d = mujoco.MjData(m)
    kinds = mujoco.mjtGeom
    crops, labels = [], []
    with mujoco.Renderer(m, 480, 640) as colour, mujoco.Renderer(m, 480, 640) as numbers:
        numbers.enable_segmentation_rendering()
        for _ in range(pictures):
            m.light_diffuse[:] = rng.uniform(0.25, 0.8, (2, 1)) * rng.uniform(0.9, 1.1, (2, 3))
            m.light_pos[:, :2] = rng.uniform(-0.8, 0.8, (2, 2))
            m.vis.headlight.ambient[:] = rng.uniform(0.1, 0.45)
            m.vis.headlight.diffuse[:] = rng.uniform(0.1, 0.5)
            if rng.random() < 0.5:  # one strong light and hard shadows
                m.light_diffuse[1] = 0
                m.vis.headlight.diffuse[:] = rng.uniform(0, 0.2)
            m.geom("table").rgba[:3] = rng.uniform(0.15, 0.95) * rng.uniform(0.9, 1.1, 3)
            for i in range(PATCHES):  # edges in the background: markings, trays, the end of the table
                m.geom(f"p{i}").size[:2] = rng.uniform(0.01, 0.12, 2)
                m.geom(f"p{i}").rgba[:3] = rng.uniform(0.1, 0.95) * rng.uniform(0.8, 1.2, 3)
                body = m.body(f"p{i}").mocapid[0]
                d.mocap_pos[body] = (*rng.uniform(-0.35, 0.35, 2), 0.0003 if rng.random() < 0.7 else -1)
                d.mocap_quat[body] = (1, 0, 0, 0) if rng.random() < 0.6 else [np.cos(t := rng.uniform(0, np.pi) / 2), 0, 0, np.sin(t)]
            m.camera("top").pos[:] = (*rng.uniform(-0.15, 0.15, 2), rng.uniform(0.8, 1.25))
            m.camera("top").fovy[0] = rng.uniform(38, 58)
            tilt = rng.uniform(-0.15, 0.15, 2)
            m.camera("top").quat[:] = np.array([1, tilt[0] / 2, tilt[1] / 2, 0]) / np.linalg.norm([1, tilt[0] / 2, tilt[1] / 2])
            spots = [(x, y) for x in np.linspace(-0.27, 0.27, 4) for y in np.linspace(-0.17, 0.17, 3)]
            truth = []
            for i in range(OBJECTS):
                kind = int(rng.integers(4))
                a = rng.uniform(0.012, 0.026)
                g = m.geom(f"o{i}")
                turned = [np.cos(t := rng.uniform(0, np.pi) / 2), 0, 0, np.sin(t)]
                if kind == 0:
                    size, shape = (a, a * rng.uniform(1, 1.1), a * rng.uniform(0.75, 1.25)), kinds.mjGEOM_BOX
                elif kind == 1:
                    size, shape = (a, a * rng.uniform(1.35, 2.6), a * rng.uniform(0.5, 1.6)), kinds.mjGEOM_BOX
                elif kind == 2:
                    size, shape = (a, a * rng.uniform(0.5, 2.2), 0), kinds.mjGEOM_CYLINDER
                else:  # things that are none of these: balls, eggs, lying rods
                    size, shape = [((a, 0, 0), kinds.mjGEOM_SPHERE), ((a, a * rng.uniform(1.3, 2), a), kinds.mjGEOM_ELLIPSOID), ((a * 0.7, a * rng.uniform(1, 2), 0), kinds.mjGEOM_CAPSULE)][int(rng.integers(3))]
                    if shape == kinds.mjGEOM_CAPSULE:
                        turned = list(np.array([1, 0, 0, 0]) * 0.5 + np.array([0, 1, 0, 0]) * 0.5 + np.array([0, 0, 1, 0]) * rng.uniform(-0.5, 0.5))
                        turned = list(np.array(turned) / np.linalg.norm(turned))
                g.type[0], g.size[:], g.rgba[:3] = shape, size, paint(rng)
                m.geom_rbound[g.id] = np.linalg.norm(size) + 0.02
                height = size[1] if shape == kinds.mjGEOM_CYLINDER else size[0] if shape in (kinds.mjGEOM_SPHERE, kinds.mjGEOM_CAPSULE) else size[2]
                body = m.body(f"o{i}").mocapid[0]
                d.mocap_pos[body] = (*(np.array(spots[i]) + rng.uniform(-0.02, 0.02, 2)), height)
                d.mocap_quat[body] = turned
                truth.append((g.id, kind))
            mujoco.mj_forward(m, d)
            colour.update_scene(d, "top")
            numbers.update_scene(d, "top")
            bgr = colour.render()[:, :, ::-1].copy()
            ids = numbers.render()[:, :, 0]
            for ident, kind in truth:
                v, u = np.nonzero(ids == ident)
                if len(u) < 60 or u.min() < 3 or v.min() < 3 or u.max() > 636 or v.max() > 476:
                    continue
                crops.append((crop(bgr, (int(u.min()), int(v.min()), int(np.ptp(u)) + 1, int(np.ptp(v)) + 1)) * 255).round().astype(np.uint8))
                labels.append(kind)
    np.savez_compressed(out, x=np.stack(crops), y=np.array(labels, np.int64))
    print(f"{out.name}: {len(labels)} objects, {np.bincount(labels).tolist()} of {LABELS}")


def train(data: list[Path], out: Path, epochs: int) -> None:
    import torch
    from torch import nn

    torch.manual_seed(1)
    torch.set_num_threads(4)
    parts = [np.load(p) for p in data]
    x = torch.from_numpy(np.concatenate([p["x"] for p in parts])).float() / 255
    y = torch.from_numpy(np.concatenate([p["y"] for p in parts]))
    order = torch.randperm(len(y))
    held = order[: len(y) // 10]
    order = order[len(y) // 10:]

    def layer(a: int, b: int) -> list[nn.Module]:
        return [nn.Conv2d(a, b, 3, padding=1, bias=False), nn.BatchNorm2d(b), nn.ReLU(), nn.MaxPool2d(2)]
    net = nn.Sequential(*layer(3, 16), *layer(16, 32), *layer(32, 48), nn.Flatten(), nn.Linear(48 * 16, len(LABELS)))
    steps = epochs * (len(order) // 128)
    best = torch.optim.AdamW(net.parameters(), 3e-3, weight_decay=1e-3)
    pace = torch.optim.lr_scheduler.OneCycleLR(best, 6e-3, total_steps=steps)
    for epoch in range(epochs):
        net.train()
        total = 0.0
        for batch in order[torch.randperm(len(order))][: len(order) // 128 * 128].split(128):
            a = x[batch]
            a = a[:, torch.randperm(3)]  # shape must not depend on colour
            a = a * torch.empty(len(a), 1, 1, 1).uniform_(0.7, 1.3) + torch.empty(len(a), 1, 1, 1).uniform_(-0.12, 0.12) + torch.randn_like(a) * 0.02
            turn = int(torch.randint(4, ()))
            a = torch.rot90(a, turn, (2, 3)).roll((int(torch.randint(-2, 3, ())), int(torch.randint(-2, 3, ()))), (2, 3)).clamp(0, 1)
            loss = nn.functional.cross_entropy(net(a), y[batch], label_smoothing=0.05)
            best.zero_grad()
            loss.backward()
            best.step()
            pace.step()
            total += loss.item()
        net.eval()
        with torch.no_grad():
            right = float((net(x[held]).argmax(1) == y[held]).float().mean())
        print(f"epoch {epoch + 1}/{epochs}: loss {total / (len(order) // 128):.3f}, right on the part kept for checking: {right:.3f}", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(net, (x[:2],), str(out), input_names=["picture"], output_names=["scores"], dynamic_shapes=({0: torch.export.Dim("n")},), external_data=False, verbose=False)
    print(f"{sum(p.numel() for p in net.parameters())} parameters, {out.stat().st_size} bytes")


def cell_pictures(count: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """The objects of the work cell at random places, found by the ordinary detector in the ordinary camera."""
    from yantra_ai.classify import crop
    from yantra_ai.vision import Frame, detect
    from yantra_sim import cell
    from yantra_sim.arm import ArmDriver

    rng = np.random.default_rng(seed)
    arm = ArmDriver()
    arm.initialize("evaluation", {"model": "gantry", "speed": 0})
    arm.connect()
    x, y = [], []
    try:
        heights = {n: (h[1] if kind == "cylinder" else h[2]) for n, (kind, h, *_) in cell.OBJECTS.items()}
        for _ in range(count):
            spots = rng.permutation([(-0.2, -0.13), (-0.06, -0.15), (0.05, -0.05), (-0.18, 0.08), (0.12, -0.12), (0.02, -0.17)])
            for (n, h), at in zip(heights.items(), spots, strict=False):
                t = rng.uniform(0, np.pi) / 2
                arm.e.place(n, (*(at + rng.uniform(-0.015, 0.015, 2)), h + 0.001), (np.cos(t), 0, 0, np.sin(t)))
            frame = Frame.from_json(arm.e.picture("top", depth=True))
            for d in detect(frame):
                true = {"orange": 0, "blue": 0, "red": 1, "green": 2}.get(d.colour)
                if true is not None:
                    x.append(crop(frame.bgr, d.box))
                    y.append(true)
    finally:
        arm.disconnect()
    return np.stack(x), np.array(y)


def evaluate(folder: Path, held_out: Path, samples: int, script: str) -> None:
    import onnxruntime

    data = (folder / "model.onnx").read_bytes()
    session = onnxruntime.InferenceSession(data, providers=["CPUExecutionProvider"])

    def measure(x: np.ndarray, y: np.ndarray) -> dict[str, object]:
        said = np.concatenate([session.run(None, {"picture": part})[0].argmax(1) for part in np.array_split(x.astype(np.float32), max(1, len(x) // 256))])
        table = np.zeros((len(LABELS), len(LABELS)), int)
        np.add.at(table, (y, said), 1)
        return {"objects": len(y), "accuracy": round(float((said == y).mean()), 4), "confusion": table.tolist()}
    held = np.load(held_out)
    synthetic, work_cell = measure(held["x"] / 255, held["y"]), measure(*cell_pictures(150, 2024))
    about = {
        "schema": "yantra.model/v1", "name": "shapes", "version": "1.0.0", "title": "Shapes seen from above", "task": "classify", "file": "model.onnx", "sha256": hashlib.sha256(data).hexdigest(),
        "description": "Tells blocks, boxes and cylinders on a table from other things, in a picture taken from above.",
        "input": {"shape": [3, 32, 32], "meaning": "One object with a margin of 40 %, blue-green-red, values from 0 to 1"}, "labels": LABELS, "license": "MIT",
        "training": {"data": "Pictures drawn by the simulator with random objects, colours, light and camera positions", "simulated": True, "samples": samples, "script": script},
        "measured": {"on_new_random_pictures": synthetic, "on_the_simulated_work_cell": work_cell, "note": "Rows of the confusion tables are the truth, columns the answers, both in the order of the labels. No real camera was used."}}
    (folder / "model.json").write_text(json.dumps(about, indent=2) + "\n")

    def table(result: dict[str, object]) -> str:
        rows = "\n".join(f"| {name} | " + " | ".join(map(str, row)) + " |" for name, row in zip(LABELS, result["confusion"], strict=True))  # type: ignore[call-overload]
        return f"| truth \\ answer | {' | '.join(LABELS)} |\n|{'---|' * (len(LABELS) + 1)}\n{rows}"
    (folder / "MODEL_CARD.md").write_text(f"""# shapes 1.0.0

A small convolutional network ({len(data) / 1024:.0f} KB) that tells blocks, boxes and cylinders from other things in pictures taken from above. It is a second opinion on the shape that `vision.detect` measures from depth. No motion depends on it.

**Trained only on pictures from the simulator.** It has not been tried with a real camera. Expect it to be worse there until it is trained on pictures of the real scene.

## Results

Measured by `ai/training/shapes.py evaluate` on objects that were not used for training.

New random pictures: {synthetic['accuracy']:.1%} of {synthetic['objects']} objects.

{table(synthetic)}

Pictures of the simulated work cell, found by the ordinary detector: {work_cell['accuracy']:.1%} of {work_cell['objects']} objects.

{table(work_cell)}

## Limits

- The work cell was also used to judge an earlier version, which confused boxes and blocks more often. That led to hard shadows, background edges and stronger colours in the training pictures. The positions measured here are new, the four objects are the same.
- A tall box with a square top looks like a block from above. The training pictures contain no such boxes.
- It expects one object in the middle of the picture. Overlapping objects were not part of the training.
- The numbers it gives for its certainty are not calibrated.

## Training again

`scripts/train-shapes.sh` repeats every step. Training used {samples} objects.
""")
    print(json.dumps({"new pictures": synthetic, "work cell": work_cell}))
    if min(float(str(synthetic["accuracy"])), float(str(work_cell["accuracy"]))) < 0.9:
        sys.exit("The model is right too rarely to be used.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    s = steps.add_parser("generate")
    s.add_argument("out", type=Path)
    s.add_argument("--seed", type=int, required=True)
    s.add_argument("--pictures", type=int, default=400)
    s = steps.add_parser("train")
    s.add_argument("data", type=Path, nargs="+")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--epochs", type=int, default=10)
    s = steps.add_parser("evaluate")
    s.add_argument("folder", type=Path)
    s.add_argument("--held-out", type=Path, required=True)
    s.add_argument("--samples", type=int, required=True)
    a = parser.parse_args()
    if a.step == "generate":
        generate(a.out, a.seed, a.pictures)
    elif a.step == "train":
        train(a.data, a.out, a.epochs)
    else:
        evaluate(a.folder, a.held_out, a.samples, "scripts/train-shapes.sh")
