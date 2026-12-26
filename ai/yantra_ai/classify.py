"""Says which shape a detected object has, with a small neural network.

This is a second opinion on the outline that ``vision.detect`` measures. It needs no depth.
"""

from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np

from .models import Model
from .vision import Array, Detection

SIZE = 32


def crop(bgr: Array, box: tuple[int, int, int, int]) -> Array:
    """The square around an object with a margin, as the model expects it: 3 x 32 x 32, from 0 to 1."""
    x, y, w, h = box
    side = max(w, h, 8) * 1.4
    left, top = x + w / 2 - side / 2, y + h / 2 - side / 2
    scale = SIZE / side
    move = np.array([[scale, 0, -left * scale], [0, scale, -top * scale]], np.float32)
    small = cv2.warpAffine(bgr, move, (SIZE, SIZE), flags=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return (small.astype(np.float32) / 255).transpose(2, 0, 1)


def classify(model: Model, bgr: Array, found: Sequence[Detection]) -> list[tuple[str, float]]:
    """The most likely shape of each object and the model's own estimate of how sure it is."""
    if not found:
        return []
    scores = model.run(np.stack([crop(bgr, d.box) for d in found]))
    likely = np.exp(scores - scores.max(axis=1, keepdims=True))
    likely /= likely.sum(axis=1, keepdims=True)
    return [(model.labels[int(i)], float(p[i])) for p, i in zip(likely, likely.argmax(axis=1), strict=True)]
