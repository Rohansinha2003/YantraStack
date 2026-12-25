import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, delimiter } from 'node:path'
import { spawnSync } from 'node:child_process'
import { check, run, list } from '../runtime.mjs'

const load = name => JSON.parse(readFileSync(new URL('../tasks/'+name+'.json', import.meta.url)))
test('same task, same tool pose, different joints', () => {
  const doc = load('pick')
  const a = run('sim-scara',doc), b = run('sim-gantry',doc)
  assert.ok(a.ok && b.ok)
  assert.deepEqual(a.trace.map(f => f.tcp),b.trace.map(f => f.tcp))
  assert.notDeepEqual(a.trace[0].joints,b.trace[0].joints)
  assert.deepEqual(a.trace.at(-1).block,doc.task.place)
  assert.deepEqual(doc,load('pick'))
})
test('far case reports reach, leaves task intact and allows manual retargeting', () => {
  const doc = load('far')
  const result = run('sim-scara',doc)
  assert.equal(result.code,'OUT_OF_REACH')
  assert.match(result.message,/616.1 mm exceeds 490 mm/)
  assert.equal(run('sim-gantry',doc).code,'SIMULATED')
  assert.deepEqual(doc,load('far'))
})
test('no implicit units, versions, coordinate frames, unsafe extras or unknown targets', () => {
  const d = load('pick')
  for (const doc of [null, {}, {...d,api:'v2'}, {...d,frame:'base'},
    {...d,task:{...d.task,units:'m'}}, {...d,task:{...d.task,pick:[300,null,20]}},
    {...d,rawPWM:255}, {...d,task:{...d.task,speed:500}}]) {
    assert.ok(!check('sim-scara',doc).ok)
  }
  assert.equal(check('__proto__',d).code,'UNKNOWN_TARGET')
  assert.equal(check('humanoid',d).code,'UNKNOWN_TARGET')
})
test('physical adapter cannot accept motion or user-defined pins', () => {
  const led = load('identify')
  assert.equal(list().length,6)
  assert.equal(run('uno-led',load('pick'),'/dev/ttyACM0').code,'UNSUPPORTED')
  assert.equal(run('uno-led',led).code,'PORT_REQUIRED')
  assert.equal(run('sim-led',led).code,'SIMULATED')
  assert.equal(run('sim-led',led,'/dev/ttyACM0').code,'INVALID_PORT')
  assert.ok(check('uno-led',led).ok)
  led.task.pin = 5
  assert.equal(check('uno-led',led).code,'INVALID_TASK')
})
test('sensor task is portable, repeatable and refused by devices without the sensor', () => {
  const doc = load('temperature')
  const first = run('sim-temp',doc)
  assert.equal(first.code,'SIMULATED')
  assert.deepEqual(first.reading,
    {sensor:'chipTemperature',value:25,units:'degC',raw:355,calibrated:false})
  assert.deepEqual(run('sim-temp',doc),first)
  assert.deepEqual(doc,load('temperature'))
  assert.ok(check('uno-temp',doc).ok)
  assert.equal(run('uno-temp',doc).code,'PORT_REQUIRED')
  assert.equal(run('sim-temp',doc,'/dev/ttyACM0').code,'INVALID_PORT')
  for (const id of ['sim-led','uno-led','sim-scara','sim-gantry'])
    assert.equal(run(id,doc).code,'UNSUPPORTED')
  for (const task of [{...doc.task,units:'degF'},{...doc.task,sensor:'humidity'},{...doc.task,pin:5}])
    assert.equal(check('uno-temp',{...doc,task}).code,'INVALID_TASK')
})
test('USB targets map helper replies to results', t => {
  // Replace python3 with a stub, so no port is opened.
  const dir = mkdtempSync(join(tmpdir(),'yantra-')), path = process.env.PATH
  t.after(() => { process.env.PATH = path; rmSync(dir,{recursive:true}) })
  process.env.PATH = dir + delimiter + path
  const stub = body => writeFileSync(join(dir,'python3'),'#!/bin/sh\n'+body+'\n',{mode:0o755})
  const temp = () => run('uno-temp',load('temperature'),'/dev/ttyACM0')
  // Counts reported for two real ATmega328 chips, both at 23 degC (Arduino forum topic 38139).
  for (const [raw, tolerance] of [[361,10],[391,35]]) {
    stub('[ "$2 $3" = "/dev/ttyACM0 temperature" ] && echo "YS1 TEMP '+raw+'"')
    const r = temp()
    assert.equal(r.code,'MEASURED')
    assert.equal(r.reading.raw,raw)
    assert.ok(Math.abs(r.reading.value - 23) <= tolerance, r.message)
  }
  for (const body of ['echo "YS1 TEMP 1023"','echo "YS1 TEMP 0"','echo "YS1 DONE"','echo unplugged >&2; exit 1']) {
    stub(body)
    assert.equal(temp().code,'DEVICE_ERROR')
  }
  assert.equal(temp().message,'unplugged')
  stub('[ "$3" = identify ] && echo "YS1 DONE"')
  assert.equal(run('uno-led',load('identify'),'/dev/ttyACM0').code,'ACKNOWLEDGED')
})
test('CLI emits structured failure and nonzero status on rejected task', () => {
  const r = spawnSync(process.execPath,['yantra.mjs','run','sim-scara','tasks/far.json','--json'],
    {cwd:new URL('../',import.meta.url),encoding:'utf8'})
  assert.equal(r.status,1)
  assert.equal(JSON.parse(r.stdout).code,'OUT_OF_REACH')
})
