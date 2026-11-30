import 'fake-indexeddb/auto'
import { expect, test, vi } from 'vitest'
import { addConvoUsage, foldRunUsage, initUsage, recordUsage, usageDays, usageRows } from '../src/state/usage.js'
import { db } from '../src/state/db.js'
import { utilityCall } from '../src/jobs/utility.js'

function sse(frames) {
  return new Response(frames.map((frame) => `data: ${JSON.stringify(frame)}\n\n`).join(''), {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  })
}

// USE-1: calls update the day, model, and kind row; run totals and utility spend retain their own fields.
test('usage events and run totals accumulate in their ledger rows', async () => {
  const realFetch = globalThis.fetch
  const realStorage = globalThis.localStorage
  const memory = new Map()
  globalThis.localStorage = {
    getItem: (key) => memory.get(key) ?? null,
    setItem: (key, value) => memory.set(key, String(value)),
    removeItem: (key) => memory.delete(key),
  }
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2025-06-07T12:00:00Z'))
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/chat' && init.method === 'POST') {
      return sse([
        { usage: { model: 'sentinel-utility-model', calls: 2, input: 8, output: 3, usd: 0.6, unpriced: 1 } },
        { text: 'sentinel utility result' },
        { done: true },
      ])
    }
    if (url.startsWith('/api/chat/') && init.method === 'DELETE') return new Response(null, { status: 200 })
    throw new Error(`Unexpected request ${url}`)
  }

  try {
    const day = '2025-06-07'
    const model = 'sentinel-multicall-model'
    recordUsage('chat', { model, calls: 2, input: 6, output: 1, cache_read: 2, cache_write: 3, usd: 0.4 })
    recordUsage('chat', { model, calls: 3, input: 4, output: 2, cache_read: 1, cache_write: 2, usd: 0.2 })
    const row = usageDays()[day][model].chat
    expect(row.calls, 'several calls accumulate in their day, model, and kind row').toBe(5)
    expect(row.input, 'input tokens accumulate').toBe(10)
    expect(row.cacheRead, 'cache reads remain separate from input').toBe(3)
    expect(row.cacheWrite, 'cache writes remain separate from input').toBe(5)
    expect(Object.hasOwn(usageDays()[day][model], 'utility'), 'the event adds no other kind row').toBe(false)
    expect(Object.hasOwn(usageDays(), '2025-06-08'), 'the event adds no other day').toBe(false)

    recordUsage('chat', { model: 'sentinel-missing-fields-model' })
    const missing = usageDays()[day]['sentinel-missing-fields-model'].chat
    expect(missing.calls, 'missing fields still count one call').toBe(1)
    expect(missing.input, 'missing input counts as zero').toBe(0)
    expect(missing.output, 'missing output counts as zero').toBe(0)
    expect(missing.usd, 'missing cost counts as zero').toBe(0)

    recordUsage('chat', { model: 'sentinel-unpriced-model', unpriced: true })
    const unpriced = usageDays()[day]['sentinel-unpriced-model'].chat
    expect(unpriced.calls, 'unpriced call remains counted').toBe(1)
    expect(unpriced.usd, 'unpriced call adds no dollars').toBe(0)
    expect(unpriced.unpriced, 'unpriced call increments its flag count').toBe(1)

    foldRunUsage({ 'sentinel-run-model': { calls: 4, input: 12, output: 2, usd: 0.8 } })
    const run = usageDays()[day]['sentinel-run-model'].research
    expect(run.calls, 'merged run total adds its call count to the day').toBe(4)
    expect(run.input, 'merged run total adds its token fields').toBe(12)
    expect(run.usd, 'merged run total adds its cost').toBe(0.8)

    const workspace = { usage: null }
    await utilityCall(workspace, { model: 'sentinel-utility-model', messages: [{ role: 'user', content: 'sentinel utility request' }] })
    const utilityModel = usageDays()[day]['sentinel-utility-model']
    expect(utilityModel, 'utility spend creates its model row').toBeDefined()
    const utility = utilityModel?.utility
    expect(utility, 'utility spend creates its utility row').toBeDefined()
    expect(utility.calls, 'utility spend is recorded as utility').toBe(2)
    expect(utility.usd, 'utility spend retains its cost').toBe(0.6)
    expect(Object.hasOwn(usageDays()[day]['sentinel-utility-model'], 'chat'), 'utility spend is not recorded as chat').toBe(false)
    expect(workspace.usage.calls, 'workspace usage accumulates the utility call count').toBe(2)
    expect(workspace.usage.usd, 'workspace usage accumulates the utility cost').toBe(0.6)
  } finally {
    globalThis.fetch = realFetch
    if (realStorage === undefined) delete globalThis.localStorage
    else globalThis.localStorage = realStorage
    vi.useRealTimers()
  }
})

// USE-2: usage rows filter by date, merge by model and kind, sort, skip corrupt entries, and missing stored usage is empty.
test('usage summaries filter and merge rows and tolerate empty or corrupt storage', async () => {
  const days = {
    '2025-01-01': {
      'sentinel-model-b': {
        utility: { calls: 2, input: 4, usd: 0.2 },
        chat: { calls: 1, output: 3 },
      },
      'sentinel-model-a': { chat: { calls: 2, input: 10 }, corrupt: null },
    },
    '2025-01-03': { 'sentinel-model-a': { chat: { calls: 3, input: 8 } } },
    'bad-day': null,
    'bad-container': [],
  }

  const range = usageRows(days, '2025-01-01', '2025-01-02')
  expect(range.map((row) => `${row.model}:${row.kind}`), 'date range keeps only matching model and kind rows').toEqual([
    'sentinel-model-a:chat',
    'sentinel-model-b:chat',
    'sentinel-model-b:utility',
  ])
  expect(range.find((row) => row.model === 'sentinel-model-a').calls, 'range total includes the matching day').toBe(2)

  const all = usageRows(days)
  expect(all.map((row) => `${row.model}:${row.kind}`), 'all-time rows are unique and sorted by model and kind').toEqual([
    'sentinel-model-a:chat',
    'sentinel-model-b:chat',
    'sentinel-model-b:utility',
  ])
  expect(all.find((row) => row.model === 'sentinel-model-a').calls, 'all-time rows sum across days').toBe(5)
  expect(all.some((row) => row.kind === 'corrupt'), 'corrupt stored fields are skipped').toBe(false)

  await db.usage.clear()
  await initUsage()
  expect(Object.keys(usageDays()).length, 'missing stored usage loads as empty').toBe(0)
})
