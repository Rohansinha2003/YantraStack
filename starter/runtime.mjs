// Demonstration runtime. Physical device operations: LED identification and an on-chip temperature reading.
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { plan, sample, ARM, makeTask } from './src/sim/motion.mjs'

const targets = new Map([
  ['sim-scara',  { mode: 'simulation', operation: 'pickAndPlace', model: 'scara' }],
  ['sim-gantry', { mode: 'simulation', operation: 'pickAndPlace', model: 'gantry' }],
  ['sim-led',    { mode: 'simulation', operation: 'identify' }],
  ['uno-led',    { mode: 'USB LED only', operation: 'identify' }],
  ['sim-temp',   { mode: 'simulation', operation: 'readSensor' }],
  ['uno-temp',   { mode: 'USB sensor only', operation: 'readSensor' }]
])
const usbTargets = new Set(['uno-led', 'uno-temp'])
export function list() {
  return Array.from(targets, ([id, { mode, operation }]) => ({id, mode, operation}))
}

function exactKeys(obj, keys) {
  return obj !== null && typeof obj === 'object' && !Array.isArray(obj)
    && Object.keys(obj).length === keys.length && keys.every(k => Object.hasOwn(obj, k))
}

// ATmega328P on-chip sensor, in 10-bit ADC counts against the 1.1 V reference. This is Arduino's
// published fit (playground.arduino.cc/Main/InternalTemperatureSensor). The chip datasheet's
// table 24-2 implies 292 counts at 25 degC, but reported boards read about 345 to 390 at room
// temperature. With that spread, an uncalibrated value can be off by 30 degC or more.
const SIM_RAW = 355
function temperatureReading(raw) {
  const value = Math.round((raw - 324.31) / 1.22)
  return { sensor: 'chipTemperature', value, units: 'degC', raw, calibrated: false }
}
const describe = r => 'Chip temperature about ' + r.value + ' degC, uncalibrated (raw ' + r.raw + ').'

function callUno(command, port) {
  const script = fileURLToPath(new URL('./adapters/identify.py', import.meta.url))
  const r = spawnSync('python3', [script, port, command], {encoding:'utf8', timeout:10000})
  if (r.error || r.status !== 0)
    return {error: r.error?.message || r.stderr?.trim() || 'No valid completion reply.'}
  return {reply: r.stdout.trim()}
}
const fail = (target, code, message) => ({target, ok:false, code, message})

export function check(target, doc) {
  const driver = targets.get(target)
  if (!driver) return fail(target, 'UNKNOWN_TARGET', 'Choose a target from list.')
  if (doc?.api !== 'yantra/v1') return fail(target, 'INVALID_API', 'Expected yantra/v1.')
  const task = doc.task
  if (task?.operation !== driver.operation)
    return fail(target, 'UNSUPPORTED', 'This target only supports ' + driver.operation + '.')
  if (task.operation === 'identify') {
    if (!exactKeys(doc, ['api', 'task']) || !exactKeys(task, ['operation']))
      return fail(target, 'INVALID_TASK', 'Identify has no parameters.')
    return { target, ok:true, code:'COMPATIBLE', message:'Three LED pulses. No connection attempted.' }
  }
  if (task.operation === 'readSensor') {
    if (!exactKeys(doc, ['api', 'task']) || !exactKeys(task, ['operation', 'sensor', 'units']) ||
        task.sensor !== 'chipTemperature' || task.units !== 'degC')
      return fail(target, 'INVALID_TASK', 'Use sensor chipTemperature and units degC, as in tasks/temperature.json.')
    return { target, ok:true, code:'COMPATIBLE', message:'One chip temperature reading. No connection attempted.' }
  }
  if (!exactKeys(doc, ['api', 'frame', 'task']) || doc.frame !== 'table' ||
      !exactKeys(task, Object.keys(makeTask())) || task.units !== 'mm')
    return fail(target, 'INVALID_TASK', 'Use the table frame, mm and the fields in tasks/pick.json.')
  const path = plan(driver.model, task)
  if (!path.ok) {
    if (driver.model === 'scara' && path.message.includes('reach')) {
      const radius = Math.hypot(task.pick[0] - ARM.baseX, task.pick[1] - ARM.baseY)
      return fail(target, 'OUT_OF_REACH', 'Pick radius ' + radius.toFixed(1) +
        ' mm exceeds ' + ARM.maxR + ' mm. Try sim-gantry.')
    }
    return fail(target, 'INVALID_TASK', path.message)
  }
  return {target, ok:true, code:'PLAN_OK', message:'Demo geometry only. No collision or load checks.'}
}

export function run(target, doc, port) {
  const result = check(target, doc)
  if (!result.ok) return result
  if (!usbTargets.has(target) && port !== undefined)
    return fail(target, 'INVALID_PORT', 'Simulations accept no device port.')
  if (usbTargets.has(target) && !port)
    return fail(target, 'PORT_REQUIRED', 'Specify the USB serial port of your prepared Uno.')
  if (target === 'uno-led') {
    const r = callUno('identify', port)
    if (r.error || r.reply !== 'YS1 DONE')
      return fail(target, 'DEVICE_ERROR', r.error || 'No valid completion reply.')
    return {target, ok:true, code:'ACKNOWLEDGED', message:'Board reported completion of three LED pulses.'}
  }
  if (target === 'uno-temp') {
    const r = callUno('temperature', port)
    const raw = /^YS1 TEMP (\d{1,4})$/.exec(r.reply ?? '')?.[1]
    if (r.error || raw === undefined)
      return fail(target, 'DEVICE_ERROR', r.error || 'No valid sensor reply.')
    const reading = temperatureReading(Number(raw))
    // Rated for -40 to 85 degC. Allow 35 degC of sensor error and treat the rest as a failed read.
    if (reading.value < -75 || reading.value > 120)
      return fail(target, 'DEVICE_ERROR', 'Implausible sensor reading (raw ' + raw + ').')
    return {target, ok:true, code:'MEASURED', message:describe(reading) + ' Can be off by 30 degC or more.', reading}
  }
  if (target === 'sim-temp') {
    const reading = temperatureReading(SIM_RAW)
    return {target, ok:true, code:'SIMULATED', message:describe(reading), reading}
  }
  if (target === 'sim-led')
    return {target, ok:true, code:'SIMULATED', message:'LED on/off, on/off, on/off. Final state off.'}
  const path = plan(targets.get(target).model, doc.task)
  const trace = path.segments.map(s => sample(path, s.start))
  const final = sample(path, path.duration)
  return {target, ok:true, code:'SIMULATED', message:'Block ends at [' + final.block.join(', ') +
    '] mm in ' + path.duration + ' simulated ms.', trace:[...trace, final]}
}
