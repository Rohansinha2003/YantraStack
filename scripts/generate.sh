#!/usr/bin/env bash
# Writes every generated file again: gRPC code, the OpenAPI document, TypeScript types, robot
# descriptions and docs/reference. Tests fail when a generated file no longer matches its source.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH"
out=services/api/yantra_api/grpc_gen
mkdir -p "$out/yantra/v1"
python -m grpc_tools.protoc -I packages/protocols --python_out="$out" --pyi_out="$out" --grpc_python_out="$out" packages/protocols/yantra/v1/robot.proto
sed -i.bak 's/^from yantra\.v1 import robot_pb2/from . import robot_pb2/' "$out/yantra/v1/robot_pb2_grpc.py"
rm "$out/yantra/v1/robot_pb2_grpc.py.bak"
touch "$out/__init__.py" "$out/yantra/__init__.py" "$out/yantra/v1/__init__.py"

python - <<'PY'
import json, pathlib, tempfile
from yantra_api.app import Settings, create_app
with tempfile.TemporaryDirectory() as home:
    document = create_app(Settings(pathlib.Path(home), "sqlite://")).openapi()
pathlib.Path("packages/protocols/openapi.json").write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
PY

robots=robotics/ros2/src
for robot in six-axis scara gantry rover quadruped humanoid; do
  python -m yantra_sim.urdf "$robot" >"$robots/yantra_description/urdf/${robot//-/_}.urdf"
done
for robot in six-axis scara gantry; do
  python -m yantra_sim.urdf "$robot" control >"$robots/yantra_description/urdf/${robot//-/_}.control.xacro"
  python -m yantra_sim.urdf "$robot" srdf >"$robots/yantra_manipulation/config/${robot//-/_}.srdf"
  for what in controllers moveit; do
    python -m yantra_sim.urdf "$robot" $what >"$robots/yantra_manipulation/config/${robot//-/_}.$what.yaml"
  done
done

python - <<'PY'
import pathlib
from yantrastack import errors
lines = "".join(f'  {code}: "{kind.__name__}",\n' for code, kind in sorted(errors._CLASSES.items()))
pathlib.Path("sdk/typescript/src/error-codes.ts").write_text(f"""// Written by scripts/generate.sh from sdk/python/yantrastack/errors.py.\n/** Which class of error a code belongs to. */\nexport const CLASSES: Readonly<Record<string, string>> = {{\n{lines}}};\n""")
pathlib.Path("sdk/cpp/src/error_codes.inc").write_text("// Written by scripts/generate.sh from sdk/python/yantrastack/errors.py.\n" + "".join(f'{{"{code}", raise<{kind.__name__}>}},\n' for code, kind in sorted(errors._CLASSES.items())))
PY
if [ -x node_modules/.bin/openapi-typescript ]; then
  node_modules/.bin/openapi-typescript packages/protocols/openapi.json --default-non-nullable false -o sdk/typescript/src/openapi.ts >/dev/null
fi
if [ -x build/debug/yantrad ] || [ -x build/release/yantrad ]; then
  python scripts/docs.py  # after the OpenAPI document, which it reads
else
  echo "docs/reference is not checked: it needs the runtime. Build it with make build." >&2
fi
echo "Generated files are up to date."
