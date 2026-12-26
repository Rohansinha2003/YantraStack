#!/usr/bin/env bash
# Trains the shape classifier again: draws pictures, trains, and measures on objects it has not seen.
# Takes about a minute on a laptop. PyTorch goes into .tools/train-venv and is not needed to use the model.
set -euo pipefail
cd "$(dirname "$0")/.."
work="${1:-build/training}"
target="ai/model-registry/shapes/1.0.0"
mkdir -p "$work"
if [ ! -x .tools/train-venv/bin/python ]; then
  uv venv -q .tools/train-venv --python 3.13
  uv pip install -q --python .tools/train-venv/bin/python torch onnx onnxscript numpy
fi
pids=()
.venv/bin/python ai/training/shapes.py generate "$work/a.npz" --seed 1 --pictures 900 & pids+=($!)
.venv/bin/python ai/training/shapes.py generate "$work/b.npz" --seed 2 --pictures 900 & pids+=($!)
.venv/bin/python ai/training/shapes.py generate "$work/new.npz" --seed 777 --pictures 300 & pids+=($!)
for pid in "${pids[@]}"; do wait "$pid"; done
.tools/train-venv/bin/python ai/training/shapes.py train "$work/a.npz" "$work/b.npz" --out "$target/model.onnx" --epochs 10
samples="$(.venv/bin/python -c 'import numpy, sys; print(sum(len(numpy.load(p)["y"]) for p in sys.argv[1:]) * 9 // 10)' "$work/a.npz" "$work/b.npz")"
.venv/bin/python ai/training/shapes.py evaluate "$target" --held-out "$work/new.npz" --samples "$samples"
