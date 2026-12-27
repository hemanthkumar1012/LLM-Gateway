import assert from 'node:assert/strict'
import { test } from 'node:test'
import spaced from './src/spaced.js'

async function leave(count) {
  let now = 0
  const later = []
  const turn = spaced((next, ms) => later.push([next, now + ms]))
  const left = []
  const all = Array.from({ length: count }, () => turn().then(() => left.push(now)))
  while (later.length) {
    await null
    const [next, at] = later.shift()
    now = at
    next()
  }
  await Promise.all(all)
  return left
}

test('a train that is alone leaves at once', async () => {
  assert.deepEqual(await leave(1), [0])
})

test('answers that arrive together leave one after another', async () => {
  const left = await leave(7)
  for (let i = 1; i < left.length; i++) assert.ok(left[i] - left[i - 1] >= 90)
})

test('thirty at once are all on their way within seven seconds', async () => {
  const left = await leave(30)
  assert.equal(left.length, 30)
  assert.ok(left.at(-1) < 7000, `the last one left after ${left.at(-1)} ms`)
})
