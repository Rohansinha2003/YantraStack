#!/usr/bin/env bash
# Runs the tests. Usage: scripts/test.sh [group...]
# Groups: native python starter lint typescript studio e2e. Without arguments: everything that is installed.
# One more, only when it is asked for: containers. It builds the image, so it needs Docker and some minutes.
# Groups that do not depend on each other run at the same time. Output is kept in build/test-results/.
# shellcheck disable=SC2329  # the groups are functions that are called by their name
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export PATH="$PWD/.venv/bin:$PATH"
workers="${PYTEST_WORKERS:-4}"
results=build/test-results
mkdir -p "$results"
rm -f "$results"/*.txt "$results"/*.code

native() { scripts/build.sh debug && ctest --test-dir build/debug --output-on-failure; }
python() { python3 -m pytest -n "$workers" --tb=short --junitxml="$results/python.xml"; }
starter() { (cd starter && node --test && python3 -B -m unittest discover -s tests); }
lint() {
  ruff check . &&
    mypy sdk/python/yantrastack services/api/yantra_api simulation/mujoco/yantra_sim ai/yantra_ai &&
    grep -rIlE --exclude-dir=__pycache__ '^#!/(usr/)?bin/(env bash|bash|sh)$' scripts os drivers infrastructure tests | xargs shellcheck
}
typescript() { npm run typecheck --silent -w sdk/typescript && npm test --silent -w sdk/typescript; }
studio() { npm run typecheck --silent -w apps/studio && npm test --silent -w apps/studio; }
containers() { YANTRA_TEST_CONTAINERS=1 python3 -m pytest --tb=short tests/containers; }
e2e() { npm run build --silent -w apps/studio && npm run e2e --silent -w apps/studio; }

groups=("$@")
if [ ${#groups[@]} -eq 0 ]; then
  groups=(native python starter lint)
  [ -d node_modules ] && groups+=(typescript studio e2e)
fi

[ -x build/release/yantrad ] || scripts/build.sh release || exit 1

run() {
  "$1" >"$results/$1.txt" 2>&1
  echo $? >"$results/$1.code"
}
last=""
for group in "${groups[@]}"; do
  # The browser tests need the whole computer, so they run after everything else.
  if [ "$group" = e2e ]; then last=e2e; else run "$group" & fi
done
wait
[ -n "$last" ] && run e2e

failed=0
for group in "${groups[@]}"; do
  code="$(cat "$results/$group.code" 2>/dev/null || echo 1)"
  if [ "$code" = 0 ]; then
    printf '  ok    %-11s %s\n' "$group" "$(grep -E '([0-9]+ passed|tests passed|pass [0-9]+|All checks passed|Tests +[0-9]+)' "$results/$group.txt" | tail -1 | sed 's/\x1b\[[0-9;]*m//g')"
  else
    printf '  FAIL  %-11s see %s\n' "$group" "$results/$group.txt"
    tail -25 "$results/$group.txt" | sed 's/^/        /'
    failed=1
  fi
done
exit $failed
