import test from 'node:test'
import assert from 'node:assert/strict'
import { ARM, DURATION_MS, HOME, STAGES, makeTask, plan, sample, solve } from './motion.mjs'

const close = (a,b,tol=1e-7) => assert.ok(Math.abs(a-b) < tol, `${a} vs ${b}`)
function verifyFrame(robot, frame) {
  const [x,y,z] = frame.tcp
  const j = frame.joints
  assert.ok(j)
  if (robot === 'scara') {
    const { baseX, baseY, l1, l2 } = ARM
    close(baseX+l1*Math.cos(j.shoulder)+l2*Math.cos(j.shoulder+j.elbow), x)
    close(baseY+l1*Math.sin(j.shoulder)+l2*Math.sin(j.shoulder+j.elbow), y)
    close(j.shoulder+j.elbow+j.wrist, 0)
  } else {
    close(j.x,x)
    close(j.y,y)
  }
  close(j.z,z)
  assert.ok(frame.block[2] >= 20)
  if (frame.attached) {
    close(frame.jawGap,40)
    assert.deepEqual(frame.tcp,frame.block)
  }
}

test('One immutable task works on both robots with identical tool paths', () => {
  const task = makeTask()
  const original = JSON.stringify(task)
  const a = plan('scara', task), b = plan('gantry', task)
  assert.ok(a.ok && b.ok)
  assert.equal(a.duration,DURATION_MS)
  assert.equal(b.duration,DURATION_MS)
  const stages = new Set()
  for (let t = 0; t <= DURATION_MS; t += 10) {
    const s = sample(a,t), g = sample(b,t)
    assert.deepEqual(s.tcp,g.tcp)
    assert.deepEqual(s.block,g.block)
    stages.add(s.stage)
    verifyFrame('scara',s)
    verifyFrame('gantry',g)
  }
  assert.deepEqual([...stages], [...STAGES,'Complete'])
  assert.equal(JSON.stringify(task),original)
  assert.deepEqual(sample(a,-10).tcp, HOME)
  assert.deepEqual(sample(b,10000).block,task.place)
})

test('Reach failure is recoverable by switching robots without changing task', () => {
  const far = makeTask(700,160)
  const arm = plan('scara',far)
  assert.equal(arm.ok,false)
  assert.match(arm.message,/Gantry/)
  assert.throws(() => sample(arm,0))
  const gantry = plan('gantry',far)
  assert.ok(gantry.ok)
  assert.deepEqual(sample(gantry,7200).block,far.place)
  assert.ok(plan('scara',makeTask(590,300)).ok)
  assert.equal(plan('scara',makeTask(591,300)).ok,false)
})

test('Invalid coordinates, occupied drop area and unknown robots fail cleanly', () => {
  for (const task of [null,{},makeTask(NaN,10),makeTask(480,400),makeTask(800,450),makeTask(220,501)]) {
    assert.equal(plan('scara',task).ok,false)
  }
  assert.equal(plan('unknown',makeTask()).ok,false)
  assert.equal(solve('scara',[100,300,20]),null)
  assert.equal(solve('gantry',[200,300,2]),null)
})

test('Seek and replay give the same result. Attachment changes continuously at stage boundaries', () => {
  const p = plan('scara')
  const before = sample(p,3900)
  sample(p,7200)
  assert.deepEqual(before,sample(p,3900))
  for (const {end} of p.segments) {
    const a = sample(p,end-0.01), b = sample(p,end)
    a.block.forEach((n,i) => close(n,b.block[i],0.001))
    a.tcp.forEach((n,i) => close(n,b.tcp[i],0.001))
    close(a.jawGap,b.jawGap,0.001)
  }
})

test('Grid sweep checks joint solutions throughout reachable paths', () => {
  for (const robot of ['scara','gantry']) {
    for (let x=220; x<=780; x+=20) for (let y=100; y<=500; y+=20) {
      const p = plan(robot, makeTask(x,y))
      const expected = Math.hypot(x-480,y-400)>=80 && (robot==='gantry'||Math.hypot(x-100,y-300)<=490)
      assert.equal(p.ok,expected)
      if (!p.ok) continue
      for (let t=0; t<=7200; t+=120) verifyFrame(robot,sample(p,t))
    }
  }
})
