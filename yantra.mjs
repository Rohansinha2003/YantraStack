#!/usr/bin/env node
import { readFileSync } from 'node:fs'
import { list, check, run } from './runtime.mjs'

const args = process.argv.slice(2)
const json = args.at(-1) === '--json'
if (json) args.pop()
const [cmd, target, file, port] = args
const read = path => JSON.parse(readFileSync(path, 'utf8'))
const example = name => read(new URL('./tasks/' + name + '.json', import.meta.url))
const usage = [
  'node yantra.mjs demo',
  'node yantra.mjs list',
  'node yantra.mjs check TARGET TASK.json',
  'node yantra.mjs run TARGET TASK.json [USB_PORT]',
  'Append --json for machine-readable output.'
].join('\n')
function print(result) {
  if (json) console.log(JSON.stringify(result, null, 2))
  else console.log(result.target.padEnd(13), result.code.padEnd(15), result.message)
}
function main() {
  if (!cmd || cmd === '--help') return console.log(usage)
  if (cmd === 'list' && args.length === 1)
    return json ? console.log(JSON.stringify(list(),null,2)) : console.table(list())
  if (cmd === 'demo' && args.length === 1) {
    const rows = []
    for (const name of ['pick', 'far']) {
      const doc = example(name)
      if (!json) console.log('\n' + name + '.json   pick [' + doc.task.pick.join(', ') + '] mm')
      for (const id of ['sim-scara', 'sim-gantry']) {
        const r = run(id, doc)
        const rejected = name === 'far' && id === 'sim-scara'
        if (r.code !== (rejected ? 'OUT_OF_REACH' : 'SIMULATED')) process.exitCode = 1
        rows.push({example:name, ...r})
        if (!json) print(r)
      }
    }
    if (json) console.log(JSON.stringify(rows,null,2))
    else console.log('\nThe far SCARA rejection is expected. No hardware connected by this demo.')
    return
  }
  if (!(cmd === 'check' && args.length === 3 || cmd === 'run' && [3,4].includes(args.length)))
    throw Error(usage)
  const doc = read(file)
  const result = cmd === 'check' ? check(target,doc) : run(target,doc,port)
  print(result)
  if (!result.ok) process.exitCode = 1
}
try { main() }
catch (e) {
  console.error(json ? JSON.stringify({ok:false, code:'INPUT_ERROR', message:e.message}) : e.message)
  process.exitCode = 2
}
