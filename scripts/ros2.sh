#!/usr/bin/env bash
# The ROS 2 workspace of YantraStack.
#   scripts/ros2.sh setup         install ROS 2 into the project, on computers without /opt/ros/jazzy (about 3.5 GB)
#   scripts/ros2.sh build         build the packages in robotics/ros2/src
#   scripts/ros2.sh test [ARGS]   build and run their tests; ARGS go to pytest
#   scripts/ros2.sh run CMD...    run a command with the workspace loaded, for example:
#                                 scripts/ros2.sh run ros2 launch yantra_bridge robot.launch.py device:=sim-rover-01 robot:=rover
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD workspace=$PWD/robotics/ros2
export PIXI_HOME=$root/.tools/pixi PIXI_CACHE_DIR=$root/.tools/pixi/cache
pixi=$PIXI_HOME/bin/pixi
native=/opt/ros/${YANTRA_ROS_DISTRO:-jazzy}/setup.bash

# Only this computer, and a domain of its own, so that a test never talks to a robot on the network.
export ROS_AUTOMATIC_DISCOVERY_RANGE=${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST} ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-42}

inside() {  # run a command with ROS 2 and, once it is built, with the workspace
  # shellcheck disable=SC2016 # the variables belong to the inner shell
  local load='set +u; for f in "$YANTRA_ROS_SETUP" "$YANTRA_ROS_WORKSPACE/install/local_setup.bash"; do if [ -f "$f" ]; then . "$f"; fi; done; set -u; exec "$@"'
  export YANTRA_ROS_WORKSPACE=$workspace
  if [ -f "$native" ]; then
    YANTRA_ROS_SETUP=$native bash -c "$load" ros2.sh "$@"
  elif [ -x "$pixi" ] && [ -d "$workspace/.pixi/envs/full" ]; then
    # CycloneDDS, the default of this distribution, finds nothing over the loopback interface of macOS. Fast DDS does.
    if [ "$(uname)" = Darwin ] && [ "$ROS_AUTOMATIC_DISCOVERY_RANGE" = LOCALHOST ]; then
      export ROS_AUTOMATIC_DISCOVERY_RANGE=SYSTEM_DEFAULT FASTRTPS_DEFAULT_PROFILES_FILE=$workspace/fastdds-macos.xml
    fi
    RMW_IMPLEMENTATION=${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp} YANTRA_ROS_SETUP='' "$pixi" run --manifest-path "$workspace/pixi.toml" --frozen -e full bash -c "$load" ros2.sh "$@"
  else
    echo "ROS 2 is not installed. On Ubuntu 24.04 install ros-jazzy-desktop, elsewhere run: scripts/ros2.sh setup" >&2
    exit 3
  fi
}

build() {
  cd "$workspace"
  if ! inside colcon --log-level error build --base-paths src "$root/sdk/cpp" --merge-install --event-handlers console_stderr- --cmake-args -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF "$@"; then
    tail -n 60 log/latest_build/*/stderr.log >&2
    exit 1
  fi
  cd "$root"
}

case ${1:-} in
  setup)
    if [ -f "$native" ]; then
      echo "ROS 2 is already installed: $native"
      exit 0
    fi
    if [ ! -x "$pixi" ]; then
      echo "Installing pixi into .tools"
      curl -fsSL https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
    fi
    "$pixi" install --manifest-path "$workspace/pixi.toml" --frozen -e full
    ;;
  build) shift && build "$@" ;;
  test)
    shift
    build
    inside python -m pytest -q "$workspace/tests" "$@"
    ;;
  run) shift && inside "$@" ;;
  *) sed -n '2,8s/^# \{0,1\}//p' "$0" && exit 2 ;;
esac
