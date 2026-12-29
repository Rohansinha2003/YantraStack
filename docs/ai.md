# Requests in words, and seeing

You describe what should happen, YantraStack proposes steps, and nothing moves before a person has approved them. This works without a network and without a language model. A model can help with freer language. It never controls the machine.

```bash
yantra ask "put the red box on the second shelf"
```

```text
Proposal p-1a2b66d870d-a22e2715 for sim-arm-01 (simulation), understood by: offline
  1. Pick up the red box on the table at x -0.020, y -0.149 m and put it on: Second shelf
     rehearsed: succeeds in 7.5 s
Run this in simulation? [y/N]
```

In Studio the same is under **Workspace**, *Ask*.

## From a sentence to a movement

| Step | Done by | Result |
|---|---|---|
| 1. Look | Camera and [vision](#finding-objects) | A numbered list of objects with measured positions and sizes |
| 2. Collect | The device | What it can do, and the places it knows |
| 3. **Interpret** | **Rules, Claude or a local model** | Choices from these lists: an action, the number of an object, the name of a place. Or a question |
| 4. Check | Ordinary code | Everything that is not in the lists is refused |
| 5. Plan | The device | Reach, limits, collisions |
| 6. Rehearse | A copy of the simulation | Whether it succeeds, and how long it takes |
| 7. Approve | **A person, by name** | Without it, nothing goes on. A proposal is valid for 5 minutes |
| 8. Carry out | The runtime | Each step is planned and checked again, with all rules for [physical motion](safety.md) |
| 9. Look again | Camera | A report: what was asked, who approved, what happened, and whether the object is there |

The model only takes part in step 3. It has no tools and no connection to the runtime. It cannot give a coordinate, a speed or a joint position, because the form of its answer has no place for one. A wrong or manipulated answer can at worst choose a wrong object from the list, and the person sees that in step 7.

A physical machine has no copy to rehearse on. It is planned and checked, and the proposal says so.

## What the offline rules understand

Short English requests about colours (red, orange, yellow, green, blue, purple), shapes (block, box, cylinder), size, side, and places the machine knows:

- `put all blue things on the tray, then go home`
- `put the biggest box on the first shelf`
- `where is the red box?`
- `go to station b, then back to the dock` with a mobile robot
- `wave` with the humanoid
- `stop`, which ends what runs on the machine at once. It is not an emergency stop

They ask when something is unclear (`Which one do you mean: First shelf, Second shelf?`), name the words they do not know, and refuse sentences with *not* or *except*, which are easily misread.

## Claude

```bash
uv pip install -e '.[claude]'
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
yantra ask --provider claude "tidy up the table"
```

For Studio, store an API key under **Settings**, **Privacy**, and choose Claude there. The key is kept encrypted and is never shown again.

- The model is `claude-opus-5-6`. It needs an account that keeps data for 30 days. **An organization with zero data retention has to choose `claude-opus-5-5`** in the settings.
- If the model declines a request for safety reasons, the API passes it on to another Claude model by itself (`fallbacks: "default"`).
- Requests cost money. A request is one call.

This was tested against a stand-in for the API only, because no account was available. Nobody has measured how well Claude interprets requests here.

## A model in your own network

Any server that offers `/v1/chat/completions` and can force an answer into a JSON schema:

```bash
export YANTRA_LOCAL_LLM_URL=http://127.0.0.1:11434/v1 YANTRA_LOCAL_LLM_MODEL=name-of-the-model
yantra ask --provider local "tidy up the table"
```

Addresses outside the local network are refused. This, too, was tested against a stand-in only.

## What leaves this computer

| Interpreter | Gets |
|---|---|
| Offline rules | nothing leaves the computer |
| Claude, a server in the network | your words, the names, sizes and positions of the objects, the places, and sensor values |
| with `--share-picture`, or the setting in Studio | the camera picture as well |

## Finding objects

```bash
yantra see sim-arm-01 --save picture.png
```

| Part | How it works | Measured, in simulation |
|---|---|---|
| Detection and measurement | Classical image processing on a picture with depth: finds coloured objects and measures position, size and shape | Position within 0.3 to 0.7 mm from the camera above the table |
| Tracking | Each object keeps its number from picture to picture, also while something hides it for a moment | No number lost in 300 random runs at 30 pictures a second |
| Classification | A small neural network gives a second opinion on the shape | 98 % on new random pictures, 96 % in the work cell |

In Python: `from yantra_ai.vision import grab, detect`. The example application [object-detection](../examples/apps/object-detection) uses it inside the sandbox.

Models are ONNX files with a description of what they were trained on and how they were measured. They are signed and versioned like applications, and run on the processor or, where ONNX Runtime supports it, on the graphics processor:

```bash
yantra models list
yantra models show shapes
yantra models benchmark shapes
yantra models package my-model/      # a folder with model.json and the .onnx file
yantra models add my-model-1.0.0.ymodel
```

`scripts/train-shapes.sh` trains the included network again, from pictures that the simulator draws.

## Limits

- **No picture from a real camera was ever used.** Colours, light and noise of a real scene will need other thresholds, and probably another model.
- With an ordinary camera without depth, the picture is shown and nothing is looked for. See the driver [camera](../drivers/cameras/camera/README.md).
- Only objects with one clear colour are found, and only with a camera that measures depth. There is no general object detector, no recognition of people, and no depth from a single ordinary picture.
- The rules know English only.
- The assistant uses a fixed list of actions: pick and place, go home, open and close the gripper, go to a place, stand, wave, identify. Other operations of a machine can be used in applications, not in words.
