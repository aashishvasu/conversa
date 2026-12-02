import { test, expect } from 'vitest'
import { insertGeneratedCards } from '../src/prompt/cardMutations.js'
import { parseGeneratedCards } from '../src/prompt/cards.js'
import { generateTitle } from '../src/jobs/titles.js'
import { refreshMemory } from '../src/jobs/memory.js'
import { sendWindow } from '../src/prompt/payload.js'

// Sentinels planted in the model replies; each must land as the content of exactly one card.
const CARD_CASES = [
  {
    name: 'list inside code fences',
    reply: '```json\n[{"triggers": "dragon", "content": "sentinel-dragon"}, {"triggers": "wyrm", "content": "sentinel-wyrm"}]\n```',
    sentinels: ['sentinel-dragon', 'sentinel-wyrm'],
  },
  {
    name: 'list surrounded by prose',
    reply: 'Here you go:\n\n[{"triggers": "dragon", "content": "sentinel-dragon"}]\n\nHope those help.',
    sentinels: ['sentinel-dragon'],
  },
  {
    name: 'fields trimmed',
    reply: '[{"triggers": " dragon ", "content": " sentinel-dragon "}]',
    sentinels: ['sentinel-dragon'],
  },
  {
    name: 'empty card dropped',
    reply: '[{"triggers": "ghost", "content": "   "}, {"triggers": "dragon", "content": "sentinel-dragon"}]',
    sentinels: ['sentinel-dragon'],
  },
]

const ERROR_CASES = [
  ['no list in the reply', 'I could not make any cards out of that text.'],
  ['no usable entries', '[123, "card", null]'],
]

// UTIL-4: generated cards are read out of the model's reply and each inserted card gets its own id.
test('generated cards are read out of the model reply and inserted with their own ids', () => {
  const seenIds = new Set()
  for (const c of CARD_CASES) {
    const owner = { cards: [] }
    insertGeneratedCards(owner, parseGeneratedCards(c.reply))
    expect(owner.cards.length, c.name).toBe(c.sentinels.length)
    expect(owner.cards.map((card) => card.content), c.name).toEqual(c.sentinels)
    for (const card of owner.cards) {
      expect(card.triggers, c.name).toBe(card.triggers.trim())
      expect(card.content, c.name).toBe(card.content.trim())
      expect(seenIds.has(card.id), `${c.name}: card id reused`).toBe(false)
      seenIds.add(card.id)
    }
  }
  for (const [name, reply] of ERROR_CASES) {
    const owner = { cards: [] }
    let error
    try {
      insertGeneratedCards(owner, parseGeneratedCards(reply))
    } catch (e) {
      error = e
    }
    expect(error instanceof Error && error.message.length > 0, name).toBe(true)
    expect(owner.cards, name).toEqual([])
  }
})

function stream(frames) {
  return new Response(frames.map((frame) => `data: ${JSON.stringify(frame)}\n\n`).join(''), {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  })
}

// UTIL-3: successful memory refresh summarizes summarize_n turns above the send window and records coverage; failure leaves existing memory unchanged.
test('memory refresh summarizes the configured window and preserves memory on failure', async () => {
  const realFetch = globalThis.fetch
  const realStorage = globalThis.localStorage
  const storage = new Map()
  globalThis.localStorage = {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  }
  let fail = false
  const requests = []
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/chat' && init.method === 'POST') {
      const body = JSON.parse(init.body)
      requests.push(body)
      return fail
        ? stream([{ error: { code: 'sentinel-failure', message: 'sentinel-failure' } }])
        : stream([{ text: '  sentinel-new-memory  ' }, { done: true }])
    }
    if (url.startsWith('/api/chat/') && init.method === 'DELETE') return new Response(null, { status: 200 })
    throw new Error(`Unexpected request ${url}`)
  }

  try {
    const convo = {
      id: 'sentinel-memory-success',
      memory: 'sentinel-old-memory',
      memoryCount: 0,
      messages: Array.from({ length: 8 }, (_, index) => ({
        id: `turn-${index}`,
        role: index % 2 ? 'assistant' : 'user',
        content: `sentinel-turn-${index}`,
      })),
    }
    const settings = { use_memory: true, num_messages_to_send: 2, summarize_n: 3, utility_model: 'sentinel-utility-model' }
    await refreshMemory(convo, settings)

    expect(requests.length, 'successful refresh sends a summary request').toBeGreaterThan(0)
    const transcript = requests[0].messages[0].content
    for (const index of [3, 4, 5]) expect(transcript.includes(`sentinel-turn-${index}`), `successful refresh includes summarized turn ${index}`).toBe(true)
    for (const index of [0, 1, 2, 6, 7]) expect(transcript.includes(`sentinel-turn-${index}`), `successful refresh excludes turn outside summary window ${index}`).toBe(false)
    expect(convo.memory, 'successful refresh stores the trimmed summary').toBe('sentinel-new-memory')
    expect(convo.memoryCount, 'successful refresh records covered message count').toBe(6)
    expect(sendWindow(convo, settings)[0].id, 'request window starts where the summary coverage ends').toBe('turn-6')
    expect(requests[0].enabled_tools, 'memory request carries no tools').toEqual([])

    fail = true
    const failed = { id: 'sentinel-memory-failure', memory: 'sentinel-existing-memory', memoryCount: 2, messages: convo.messages }
    const before = requests.length
    await refreshMemory(failed, settings).catch(() => {})
    expect(requests.length > before, 'failed refresh reaches the chat endpoint').toBe(true)
    expect(failed.memory, 'failed refresh leaves the existing summary unchanged').toBe('sentinel-existing-memory')
    expect(failed.memoryCount, 'failed refresh leaves existing coverage unchanged').toBe(2)
  } finally {
    globalThis.fetch = realFetch
    if (realStorage === undefined) delete globalThis.localStorage
    else globalThis.localStorage = realStorage
  }
})

// UTIL-2
test('title and memory jobs use their own tool-free transports', async () => {
  const realFetch = globalThis.fetch
  const realStorage = globalThis.localStorage
  const storage = new Map()
  globalThis.localStorage = {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  }
  const requests = []
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'POST') {
      requests.push({ url, body: JSON.parse(init.body) })
      if (url === '/api/complete') return Response.json({ text: 'sentinel utility reply' })
      if (url === '/api/chat') return stream([{ text: 'sentinel utility reply' }, { done: true }])
    }
    if (init.method === 'DELETE' && url.startsWith('/api/chat/')) return new Response(null, { status: 200 })
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    const messages = [
      { id: 'old', role: 'user', content: 'sentinel previous turn' },
      { id: 'recent', role: 'assistant', content: 'sentinel recent reply' },
    ]
    const convo = { id: 'sentinel-utility-owner', messages }
    const memorySettings = { use_memory: true, num_messages_to_send: 1, summarize_n: 1, utility_model: 'sentinel-utility-model' }
    const cases = [
      { name: 'title', url: '/api/complete', run: () => generateTitle(convo, 'sentinel-utility-model') },
      { name: 'memory first', url: '/api/chat', run: () => refreshMemory(convo, memorySettings) },
      { name: 'memory second', url: '/api/chat', run: () => refreshMemory(convo, memorySettings) },
    ]
    const turnIds = []
    for (const c of cases) {
      const before = requests.length
      await c.run()
      expect(requests.length - before, `${c.name}: one request`).toBe(1)
      const request = requests[before]
      expect(request.url, `${c.name}: endpoint`).toBe(c.url)
      expect(Array.isArray(request.body.enabled_tools), `${c.name}: tool list exists`).toBe(true)
      expect(request.body.enabled_tools.length, `${c.name}: no tools`).toBe(0)
      if (c.url === '/api/chat') {
        expect(typeof request.body.turn_id, `${c.name}: turn id is text`).toBe('string')
        expect(request.body.turn_id.length, `${c.name}: turn id is nonempty`).toBeGreaterThan(0)
        expect(request.body.turn_id, `${c.name}: turn id differs from owner`).not.toBe(convo.id)
        turnIds.push(request.body.turn_id)
      }
    }
    expect(turnIds[0], 'memory turn ids: each job has its own id').not.toBe(turnIds[1])
  } finally {
    globalThis.fetch = realFetch
    if (realStorage === undefined) delete globalThis.localStorage
    else globalThis.localStorage = realStorage
  }
})