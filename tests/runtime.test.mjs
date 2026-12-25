import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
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
  assert.equal(list().length,4)
  assert.equal(run('uno-led',load('pick'),'/dev/ttyACM0').code,'UNSUPPORTED')
  assert.equal(run('uno-led',led).code,'PORT_REQUIRED')
  assert.equal(run('sim-led',led).code,'SIMULATED')
  assert.equal(run('sim-led',led,'/dev/ttyACM0').code,'INVALID_PORT')
  assert.ok(check('uno-led',led).ok)
  led.task.pin = 5
  assert.equal(check('uno-led',led).code,'INVALID_TASK')
})
test('CLI emits structured failure and nonzero status on rejected task', () => {
  const r = spawnSync(process.execPath,['yantra.mjs','run','sim-scara','tasks/far.json','--json'],
    {cwd:new URL('../',import.meta.url),encoding:'utf8'})
  assert.equal(r.status,1)
  assert.equal(JSON.parse(r.stdout).code,'OUT_OF_REACH')
})
