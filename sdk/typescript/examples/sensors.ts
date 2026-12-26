// Prints the sensors of a device until you press Ctrl-C:
//   YANTRA_TOKEN=... node examples/sensors.ts uno-1
import { Yantra } from "@yantrastack/sdk";

const [device = "uno-1", readings = "0"] = process.argv.slice(2);
const yantra = new Yantra({ url: process.env["YANTRA_URL"], token: process.env["YANTRA_TOKEN"] });
const robot = await yantra.connect(device);
let left = Number(readings) || Infinity;
const stop = robot.watch(({ channels }) => {
  for (const [name, s] of Object.entries(channels["sensors"] ?? {}) as [string, { value: number; unit: string; quality: string }][]) console.log(`${name}: ${s.value} ${s.unit} (${s.quality})`);
  if (--left === 0) { stop(); yantra.close(); }
}, { hz: 2, channels: ["sensors"] });
