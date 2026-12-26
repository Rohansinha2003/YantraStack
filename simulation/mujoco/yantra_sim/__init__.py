"""Simulated robots with MuJoCo physics, packaged as ordinary YantraStack drivers."""

import ctypes.util
import os
import sys

if sys.platform == "linux":
    # Draw camera pictures without a screen: on the graphics chip, or on the processor. MuJoCo reads this when it is imported.
    os.environ.setdefault("MUJOCO_GL", "egl" if ctypes.util.find_library("EGL") else "osmesa")
