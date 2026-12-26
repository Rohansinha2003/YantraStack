# shapes 1.0.0

A small convolutional network (101 KB) that tells blocks, boxes and cylinders from other things in pictures taken from above. It is a second opinion on the shape that `vision.detect` measures from depth. No motion depends on it.

**Trained only on pictures from the simulator.** It has not been tried with a real camera. Expect it to be worse there until it is trained on pictures of the real scene.

## Results

Measured by `ai/training/shapes.py evaluate` on objects that were not used for training.

New random pictures: 98.0% of 3369 objects.

| truth \ answer | block | box | cylinder | other |
|---|---|---|---|---|
| block | 824 | 5 | 1 | 0 |
| box | 50 | 751 | 1 | 0 |
| cylinder | 3 | 5 | 883 | 0 |
| other | 2 | 2 | 0 | 842 |

Pictures of the simulated work cell, found by the ordinary detector: 96.3% of 600 objects.

| truth \ answer | block | box | cylinder | other |
|---|---|---|---|---|
| block | 300 | 0 | 0 | 0 |
| box | 22 | 128 | 0 | 0 |
| cylinder | 0 | 0 | 150 | 0 |
| other | 0 | 0 | 0 | 0 |

## Limits

- The work cell was also used to judge an earlier version, which confused boxes and blocks more often. That led to hard shadows, background edges and stronger colours in the training pictures. The positions measured here are new, the four objects are the same.
- A tall box with a square top looks like a block from above. The training pictures contain no such boxes.
- It expects one object in the middle of the picture. Overlapping objects were not part of the training.
- The numbers it gives for its certainty are not calibrated.

## Training again

`scripts/train-shapes.sh` repeats every step. Training used 18301 objects.
