// Moves an object with any arm. Run it with:
//   YANTRA_TOKEN=... node examples/pick-and-place.ts sim-scara-01 orange_block shelf_2
import { Yantra } from "@yantrastack/sdk";

const [device = "sim-arm-01", object_id = "orange_block", destination = "shelf_2"] = process.argv.slice(2);
const yantra = new Yantra({ url: process.env["YANTRA_URL"], token: process.env["YANTRA_TOKEN"] });
try {
  const robot = await yantra.connect(device);
  const task = robot.tasks.pickAndPlace!({ object_id, destination });
  const plan = await task.plan();
  if (!plan.valid) throw new Error(`${robot.id} cannot do this: ${plan.reason}`);
  console.log(`${robot.id} needs about ${plan.duration_s?.toFixed(1)} s.`);
  const result = await task.run({ simulation: true, onProgress: (p, stage) => console.log(`${Math.round(p * 100)} % ${stage}`) });
  console.log(`${result.state} (simulation) in ${result.duration_s?.toFixed(1)} s`);
} finally {
  yantra.close();
}
