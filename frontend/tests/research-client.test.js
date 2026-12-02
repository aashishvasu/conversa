import Dexie from 'dexie'
import { IDBFactory, IDBKeyRange } from 'fake-indexeddb'
import { nextTick, watch } from 'vue'
import { expect, test, vi } from 'vitest'

// RESF-3
test('research start sends held state and reports start failures', async () => {
  const previous = {
    indexedDB: globalThis.indexedDB,
    keyRange: globalThis.IDBKeyRange,
    dexieDB: Dexie.dependencies.indexedDB,
    dexieRange: Dexie.dependencies.IDBKeyRange,
    fetch: globalThis.fetch,
    storage: globalThis.localStorage,
  }
  globalThis.indexedDB = new IDBFactory()
  globalThis.IDBKeyRange = IDBKeyRange
  Dexie.dependencies.indexedDB = globalThis.indexedDB
  Dexie.dependencies.IDBKeyRange = IDBKeyRange
  globalThis.localStorage = { getItem: () => 'test-token', setItem() {}, removeItem() {} }
  const requests = []
  globalThis.fetch = async (url, init) => {
    if (url !== '/api/research' || init.method !== 'POST') throw new Error(`Unexpected request ${url}`)
    requests.push(JSON.parse(init.body))
    return Response.json({ detail: 'start failed' }, { status: 400 })
  }
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const { startRun, retryRun } = await import('../src/research/coordinator.js')
  try {
    await store.initStore()
    const conversation = store.createConversation()
    const run = store.createRun(conversation, 'prompt', 'reply', {}, {
      brief: {
        objective: 'sentinel objective', deliverable: 'sentinel report',
        scope: ['sentinel scope'], constraints: ['sentinel constraint'],
        questions: [{ question: 'sentinel question', reason: 'sentinel reason', default: 'sentinel default' }],
      },
    }, { research_min_sources: 30, research_max_sources: 10, model: 'sentinel-model' })
    run.checkpoint = { sentinel: 'held checkpoint' }
    run.answers = { 'sentinel question': ' ' }
    await nextTick()
    expect(await startRun(run), 'failed start: returns failure').toBe(false)
    const first = requests[0]
    expect(first.checkpoint?.sentinel, 'held checkpoint: sent to server').toBe('held checkpoint')
    expect(first.answers['sentinel question'], 'blank answer: suggested default sent').toBe('sentinel default')
    expect(first.min_sources, 'inverted bounds: lower becomes minimum').toBe(10)
    expect(first.max_sources, 'inverted bounds: higher becomes maximum').toBe(30)
    expect(first.restart_failed, 'ordinary start: failed tasks stay closed').toBe(false)
    expect(run.status, 'failed start: run marked failed').toBe('error')
    expect(typeof run.error, 'failed start: error retained').toBe('string')
    await retryRun(run)
    expect(requests.length, 'explicit retry: second start sent').toBe(2)
    expect(requests[1].restart_failed, 'explicit retry: failed tasks reopen').toBe(true)
  } finally {
    db.close()
    Dexie.dependencies.indexedDB = previous.dexieDB
    Dexie.dependencies.IDBKeyRange = previous.dexieRange
    if (previous.indexedDB === undefined) delete globalThis.indexedDB
    else globalThis.indexedDB = previous.indexedDB
    if (previous.keyRange === undefined) delete globalThis.IDBKeyRange
    else globalThis.IDBKeyRange = previous.keyRange
    if (previous.storage === undefined) delete globalThis.localStorage
    else globalThis.localStorage = previous.storage
    globalThis.fetch = previous.fetch
  }
})

function freshResearchBrowser() {
  const previous = {
    indexedDB: globalThis.indexedDB,
    keyRange: globalThis.IDBKeyRange,
    dexieDB: Dexie.dependencies.indexedDB,
    dexieRange: Dexie.dependencies.IDBKeyRange,
    fetch: globalThis.fetch,
    storage: globalThis.localStorage,
  }
  globalThis.indexedDB = new IDBFactory()
  globalThis.IDBKeyRange = IDBKeyRange
  Dexie.dependencies.indexedDB = globalThis.indexedDB
  Dexie.dependencies.IDBKeyRange = IDBKeyRange
  globalThis.localStorage = { getItem: () => 'test-token', setItem() {}, removeItem() {} }
  return () => {
    Dexie.dependencies.indexedDB = previous.dexieDB
    Dexie.dependencies.IDBKeyRange = previous.dexieRange
    for (const [key, value] of Object.entries({ indexedDB: previous.indexedDB, IDBKeyRange: previous.keyRange, localStorage: previous.storage })) {
      if (value === undefined) delete globalThis[key]
      else globalThis[key] = value
    }
    globalThis.fetch = previous.fetch
  }
}

// RESF-1
test('research preparation uses chat context and snapshots the accepted run', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const { effectiveSettings } = await import('../src/state/settings.js')
  const { chatRequest } = await import('../src/prompt/request.js')
  const { useStreamOrchestration } = await import('../src/research/orchestration.js')
  const { startRun } = await import('../src/research/coordinator.js')
  const { setImmediate } = await import('node:timers/promises')
  const preparation = Promise.withResolvers()
  const requests = []
  globalThis.fetch = async (url, init = {}) => {
    requests.push({ url, body: JSON.parse(init.body) })
    if (url === '/api/research/prepare') return preparation.promise
    if (url === '/api/research') return Response.json({ detail: 'start failed' }, { status: 400 })
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    store.setGlobalSettings({ model: 'global-model', num_messages_to_send: 8, send_system_prompt: true, use_memory: false, use_recall: false, research_depth: 2 })
    const id = store.createConversation().id
    await nextTick()
    const convo = store.conversations.value.find((item) => item.id === id)
    convo.mode = 'research'
    convo.title = 'research test'
    convo.settings.model = 'selected-model'
    convo.settings.research_depth = 5
    const workspace = store.createWorkspace('context')
    workspace.messages.push({ role: 'system', content: 'workspace prompt sentinel' })
    const doc = store.createDoc({ name: 'context document', text: 'document sentinel', source: 'test' })
    convo.workspaceId = workspace.id
    convo.docIds = [doc.id]
    const orchestration = useStreamOrchestration()
    const send = orchestration.sendResearch(convo, 'short question sentinel')
    for (let i = 0; i < 100 && !requests.length; i++) await setImmediate()
    expect(requests.length, 'preparing: request sent').toBe(1)
    expect((await db.runs.count()), 'preparing: no run created while awaiting response').toBe(0)
    const request = requests[0].body
    const chat = chatRequest(convo, effectiveSettings(convo), store.workspaceOf(convo), store.attachedDocs(convo), store.images.value)
    expect(request.model, 'selected model: preparation uses conversation model').toBe('selected-model')
    expect(request.system.includes('workspace prompt sentinel'), 'chat context: workspace prompt sent').toBe(true)
    expect(request.system.includes('document sentinel'), 'chat context: attached document sent').toBe(true)
    expect(request.system, 'chat context: same system as chat').toBe(chat.system)
    expect(request.messages[0]?.content, 'chat context: same latest message as chat').toBe(chat.messages[0]?.content)
    preparation.resolve(Response.json({ action: 'brief', brief: { objective: 'objective sentinel', deliverable: 'deliverable', scope: ['scope'], constraints: ['constraint'], questions: [{ question: 'clarification sentinel', reason: 'reason', default: 'default' }] } }))
    await send
    const user = convo.messages.find((m) => m.content === 'short question sentinel')
    const run = store.runById(user.runId)
    await startRun(run, { 'clarification sentinel': 'x' })
    expect(run?.convoId, 'accepted brief: run linked to conversation').toBe(convo.id)
    expect(run?.promptMessageId, 'accepted brief: run linked to original prompt').toBe(user.id)
    expect(convo.messages.some((m) => m.id === run?.resultMessageId && m.runId === run.id), 'accepted brief: placeholder linked to run').toBe(true)
    user.content = 'changed question'
    convo.settings.research_depth = 9
    workspace.messages[0].content = 'changed prompt'
    expect(run.input.messages.some((m) => m.content === 'short question sentinel'), 'context snapshot: original question retained').toBe(true)
    expect(run.input.system.includes('workspace prompt sentinel'), 'context snapshot: original prompt retained').toBe(true)
    expect(run.settings.research_depth, 'settings snapshot: original depth retained').toBe(5)
    const start = requests.find((item) => item.url === '/api/research')
    expect(start?.body.answers['clarification sentinel'], 'short answer: sent without replacement').toBe('x')
  } finally {
    db.close()
    restore()
  }
})

// RESF-2
test('research activity blocks its conversation and releases after failure or cancellation', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { useStreamOrchestration } = await import('../src/research/orchestration.js')
  const { setImmediate } = await import('node:timers/promises')
  const preparation = Promise.withResolvers()
  const discard = Promise.withResolvers()
  let preparationRequests = 0, discardRequests = 0, running
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/research/prepare') {
      preparationRequests++
      return preparationRequests === 1 ? preparation.promise : Response.json({ action: 'answer' })
    }
    if (url === '/api/chat') return new Response('data: {"text":"direct answer"}\n\ndata: {"done":true}\n\n')
    if (url === '/api/research' && init.method === 'POST') {
      const body = JSON.parse(init.body)
      if (body.goal === 'failure') return Response.json({ detail: 'failed' }, { status: 400 })
      return Response.json({ id: body.id, outcome: 'attached', status: 'running', phase: 'research' })
    }
    if (url.includes('/stream?')) return new Response(new ReadableStream({
      start(controller) { init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true }) },
    }))
    if (init.method === 'DELETE' && url.startsWith('/api/research/')) { discardRequests++; return discard.promise }
    if (init.method === 'DELETE' && url.startsWith('/api/chat/')) return Response.json({})
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    store.setGlobalSettings({ model: 'test-model', num_messages_to_send: 8, use_memory: false, use_recall: false, send_system_prompt: true })
    const firstId = store.createConversation().id
    const secondId = store.createConversation().id
    await nextTick()
    const first = store.conversations.value.find((c) => c.id === firstId)
    const second = store.conversations.value.find((c) => c.id === secondId)
    first.mode = second.mode = 'research'
    first.title = second.title = 'research test'
    const orchestration = useStreamOrchestration()
    const cases = [
      ['preparation', async () => {
        store.selectConversation(first.id)
        const pending = orchestration.sendResearch(first, 'preparation question')
        for (let i = 0; i < 100 && !preparationRequests; i++) await setImmediate()
        expect.soft(orchestration.preparing.value, 'preparation: own conversation blocked').toBe(true)
        expect.soft(research.cancelPreparation(first.id), 'cancel preparation: accepted').toBe(true)
        preparation.resolve(Response.json({ action: 'brief', brief: { objective: 'late', questions: [] } }))
        await pending
        expect.soft(store.activeRunOf(first.id), 'cancel preparation: late brief discarded').toBeNull()
        for (let i = 0; i < 100 && !first.messages.some((m) => m.content === 'direct answer'); i++) await setImmediate()
      }],
      ['clarification and run', async () => {
        running = store.createRun(first, 'question', 'reply', {}, { brief: { objective: 'waiting', questions: [{ question: 'q', default: 'd' }] } }, { model: 'test-model' })
        expect.soft(store.activeRunOf(first.id)?.id, 'clarification: own conversation blocked').toBe(running.id)
        expect.soft(store.activeRunOf(second.id), 'clarification: other conversation free').toBeNull()
        await research.startRun(running, { q: 'answer' })
        expect.soft(running.status, 'active: started').toBe('running')
        expect.soft(store.activeRunOf(first.id)?.id, 'active: own conversation blocked').toBe(running.id)
        expect.soft(store.activeRunOf(second.id), 'active: other conversation free').toBeNull()
        const stopping = research.stopRun(running)
        for (let i = 0; i < 100 && !discardRequests; i++) await setImmediate()
        expect.soft(discardRequests, 'stop: server discard pending').toBe(1)
        discard.resolve(Response.json({}))
        await stopping
        expect.soft(store.activeRunOf(first.id), 'stop: conversation remains free').toBeNull()
        running = null
      }],
      ['failure', async () => {
        const failed = store.createRun(first, 'failure-question', 'failure-reply', {}, { brief: { objective: 'failure', questions: [] } }, { model: 'test-model' })
        expect.soft(await research.startRun(failed), 'failure: start fails').toBe(false)
        expect.soft(store.activeRunOf(first.id), 'failure: conversation freed').toBeNull()
      }],
      ['direct answer', async () => {
        await orchestration.sendResearch(second, 'direct question')
        expect.soft(store.activeRunOf(second.id), 'direct answer: no pending brief').toBeNull()
        for (let i = 0; i < 100 && !second.messages.some((m) => m.content === 'direct answer'); i++) await setImmediate()
        expect.soft(second.messages.some((m) => m.content === 'direct answer'), 'direct answer: normal chat started').toBe(true)
      }],
    ]
    for (const [, runCase] of cases) await runCase()
  } finally {
    preparation.resolve(Response.json({ action: 'answer' }))
    discard.resolve(Response.json({}))
    if (running?.status === 'running') await research.stopRun(running)
    for (let i = 0; i < 10; i++) await setImmediate()
    db.close()
    restore()
  }
})

// RESF-2
test('research activity blocks only its conversation and releases it immediately', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { useStreamOrchestration } = await import('../src/research/orchestration.js')
  const { setImmediate } = await import('node:timers/promises')
  const preparation = Promise.withResolvers()
  const replacement = Promise.withResolvers()
  const discard = Promise.withResolvers()
  let preparationRequests = 0, discardRequests = 0, running
  let lateId, lateStart, lateDiscard, lateMode, lateStarts, lateStreams
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/research/prepare') {
      preparationRequests++
      return preparationRequests === 1 ? preparation.promise : replacement.promise
    }
    if (url === '/api/chat') return new Response('data: {"text":"direct answer"}\n\ndata: {"done":true}\n\n')
    if (url === '/api/research' && init.method === 'POST') {
      const body = JSON.parse(init.body)
      if (body.id === lateId) { lateStarts++; return lateStart.promise }
      if (body.goal === 'failure') return Response.json({ detail: 'failed' }, { status: 400 })
      return Response.json({ id: body.id, outcome: 'attached', status: 'running', phase: 'research' })
    }
    if (url.includes('/stream?')) {
      if (lateId && url.includes(lateId)) {
        lateStreams++
        if (lateMode === 'recovery' && lateStreams === 1) return Response.json({ detail: { code: 'no_such_run' } }, { status: 404 })
      }
      return new Response(new ReadableStream({
        start(controller) { init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true }) },
      }))
    }
    if (init.method === 'DELETE' && lateId && url.includes(lateId)) return lateDiscard.promise
    if (init.method === 'DELETE' && url.startsWith('/api/research/')) { discardRequests++; return discard.promise }
    if (init.method === 'DELETE' && url.startsWith('/api/chat/')) return Response.json({})
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    store.setGlobalSettings({ model: 'test-model', num_messages_to_send: 8, use_memory: false, use_recall: false, send_system_prompt: true })
    const firstId = store.createConversation().id
    const secondId = store.createConversation().id
    await nextTick()
    const first = store.conversations.value.find((c) => c.id === firstId)
    const second = store.conversations.value.find((c) => c.id === secondId)
    first.mode = second.mode = 'research'
    first.title = second.title = 'research test'
    const orchestration = useStreamOrchestration()
    const cases = [
      ['preparation', async () => {
        store.selectConversation(first.id)
        const pending = orchestration.sendResearch(first, 'preparation question')
        for (let i = 0; i < 100 && !preparationRequests; i++) await setImmediate()
        store.selectConversation(second.id)
        expect.soft(orchestration.preparing.value, 'preparation: other conversation free').toBe(false)
        store.selectConversation(first.id)
        research.cancelPreparation(first.id)
        expect.soft(orchestration.preparing.value, 'cancel preparation: conversation freed before response').toBe(false)
        const next = orchestration.sendResearch(first, 'replacement question')
        for (let i = 0; i < 100 && preparationRequests < 2; i++) await setImmediate()
        preparation.resolve(Response.json({ action: 'brief', brief: { objective: 'late', questions: [{ question: 'late question' }] } }))
        await pending
        expect.soft(orchestration.preparing.value, 'cancel preparation: replacement still preparing').toBe(true)
        expect.soft(store.activeRunOf(first.id), 'cancel preparation: late brief discarded').toBeNull()
        expect.soft(first.messages.some((m) => m.role === 'assistant'), 'cancel preparation: no late chat reply').toBe(false)
        replacement.resolve(Response.json({ action: 'answer' }))
        await next
        for (let i = 0; i < 100 && !first.messages.some((m) => m.content === 'direct answer'); i++) await setImmediate()
      }],
      ['clarification and run', async () => {
        running = store.createRun(first, 'question', 'reply', {}, { brief: { objective: 'waiting', questions: [{ question: 'q', default: 'd' }] } }, { model: 'test-model' })
        await research.startRun(running, { q: 'answer' })
        const stopping = research.stopRun(running)
        expect.soft(store.activeRunOf(first.id), 'stop: conversation freed synchronously').toBeNull()
        for (let i = 0; i < 100 && !discardRequests; i++) await setImmediate()
        expect.soft(store.activeRunOf(first.id), 'stop: conversation freed before response').toBeNull()
        discard.resolve(Response.json({}))
        await stopping
        running = null
      }],
      ['late start', async () => {
        for (const mode of ['start', 'recovery']) {
          lateMode = mode
          lateStart = Promise.withResolvers()
          lateDiscard = Promise.withResolvers()
          lateStarts = lateStreams = 0
          running = store.createRun(second, 'late-question', 'late-reply', {}, { brief: { objective: 'late', questions: [] } }, { model: 'test-model' })
          lateId = running.id
          if (mode === 'recovery') running.status = 'running'
          await nextTick()
          await store.persistNow()
          const work = mode === 'start' ? research.startRun(running) : research.tailRun(running)
          for (let i = 0; i < 100 && !lateStarts; i++) await setImmediate()
          expect(lateStarts, `${mode}: start request held`).toBe(1)
          const stopping = research.stopRun(running)
          expect.soft(store.activeRunOf(second.id), `${mode}: stop frees conversation`).toBeNull()
          lateStart.resolve(Response.json({ id: lateId, outcome: 'attached', status: 'running', phase: 'research' }))
          for (let i = 0; i < 30; i++) await setImmediate()
          expect.soft(running.status, `${mode}: late response stays cancelled`).toBe('cancelled')
          expect.soft(store.activeRunOf(second.id), `${mode}: late response keeps conversation free`).toBeNull()
          expect.soft(lateStreams, `${mode}: late response opens no stream`).toBe(mode === 'recovery' ? 1 : 0)
          lateDiscard.resolve(Response.json({}))
          await stopping
          if (running.status !== 'cancelled') await research.stopRun(running)
          await work
          expect.soft((await db.runs.get(lateId))?.status, `${mode}: cancellation stored`).toBe('cancelled')
          running = null
          lateId = null
        }
      }],
    ]
    for (const [, runCase] of cases) await runCase()
  } finally {
    preparation.resolve(Response.json({ action: 'answer' }))
    replacement.resolve(Response.json({ action: 'answer' }))
    discard.resolve(Response.json({}))
    lateStart?.resolve(Response.json({ id: lateId, outcome: 'attached', status: 'running', phase: 'research' }))
    lateDiscard?.resolve(Response.json({}))
    if (running && ['starting', 'running', 'recovering'].includes(running.status)) await research.stopRun(running)
    for (let i = 0; i < 10; i++) await setImmediate()
    db.close()
    restore()
  }
})

// RESF-4
test('research recovery keeps held state until the replacement outcome is known', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { setImmediate } = await import('node:timers/promises')
  let response, startSeen, streamCount, startCount = 0, preparationModel, streamFailure = false
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/research/prepare') {
      preparationModel = JSON.parse(init.body).model
      return Response.json({ action: 'brief', brief: { objective: 'retry', questions: [{ question: 'q', default: 'd' }] } })
    }
    if (url === '/api/research') {
      startSeen = true
      startCount++
      if (streamFailure) return Response.json({ detail: 'unexpected restart' }, { status: 400 })
      return response.promise
    }
    if (url.includes('/stream?')) {
      streamCount++
      if (streamFailure) return Response.json({ detail: 'connection failure' }, { status: 500 })
      if (streamCount === 1) return Response.json({ detail: { code: 'no_such_run', message: 'missing' } }, { status: 404 })
      return new Response(new ReadableStream({
        start(controller) { init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true }) },
      }))
    }
    if (init.method === 'DELETE') return Response.json({})
    throw new Error(`Unexpected request ${url}`)
  }
  let current, work
  try {
    await store.initStore()
    const convoId = store.createConversation().id
    await nextTick()
    await store.persistNow()
    for (const outcome of ['created', 'attached', 'resumed_from_checkpoint', 'finished']) {
      response = Promise.withResolvers()
      startSeen = false
      streamCount = 0
      const id = `recovery-${outcome}`
      await store.importData({ conversations: [], runs: [{
        id, convoId, serverId: id, status: 'running', phase: 'gathering',
        input: {}, prepared: { brief: { objective: 'objective', questions: [] } }, answers: {}, settings: { model: 'test-model' },
        checkpoint: { marker: 'held checkpoint' }, payload: { marker: 'held payload' }, spend: { usd: 2 },
        events: [{ kind: 'source', seq: 3, marker: 'held event' }], createdAt: Date.now(), updatedAt: Date.now(),
      }] })
      await nextTick()
      current = store.runById(id)
      await store.persistNow()
      work = research.tailRun(current)
      for (let i = 0; i < 100 && !startSeen; i++) await setImmediate()
      expect(startSeen, `${outcome}: replacement requested`).toBe(true)
      expect(current.payload?.marker, `${outcome}: held payload remains before response`).toBe('held payload')
      expect(current.checkpoint?.marker, `${outcome}: held checkpoint remains before response`).toBe('held checkpoint')
      expect(current.events[0]?.marker, `${outcome}: held events remain before response`).toBe('held event')
      if (outcome === 'finished') {
        const convo = store.conversations.value.find((item) => item.id === convoId)
        const reply = { id: 'recovery-finished-reply', role: 'assistant', content: '', createdAt: Date.now() }
        convo.messages.push(reply)
        current.resultMessageId = reply.id
        await nextTick()
        await store.persistNow()
        const docsBefore = await db.docs.count()
        const usageBefore = await db.usage.toArray()
        const startsBefore = startCount
        response.resolve(Response.json({ id, outcome: 'attached', status: 'done', phase: 'finished', payload: { summary: 'recovered summary', report: { text: 'recovered report' } }, spend: { models: { 'recovery-model': { calls: 1, usd: 1 } } } }))
        await work
        expect(current.status, 'finished: terminal state adopted').toBe('done')
        expect(current.payload?.summary, 'finished: result adopted').toBe('recovered summary')
        expect(startCount, 'finished: no further restart').toBe(startsBefore)
        expect(streamCount, 'finished: no further stream').toBe(1)
        expect(current.reportDocId, 'finished: no report committed').toBeFalsy()
        expect(await db.docs.count(), 'finished: no document committed').toBe(docsBefore)
        expect(reply.content, 'finished: no reply committed').toBe('')
        expect((await db.messages.get(reply.id))?.content, 'finished: no stored reply').toBe('')
        expect(await db.usage.toArray(), 'finished: no spend committed').toEqual(usageBefore)
        current = null
        continue
      }
      response.resolve(Response.json({ id, outcome, status: 'running', phase: 'research' }))
      for (let i = 0; i < 100 && streamCount < 2; i++) await setImmediate()
      expect(streamCount, `${outcome}: replacement stream attached`).toBe(2)
      if (outcome === 'created') {
        expect(current.payload, 'created: stale payload discarded').toBeNull()
        expect(current.spend, 'created: stale spend discarded').toBeNull()
        expect(current.events.length, 'created: stale events discarded').toBe(0)
      } else {
        expect(current.payload?.marker, `${outcome}: partial payload retained`).toBe('held payload')
        expect(current.spend?.usd, `${outcome}: spend retained`).toBe(2)
        if (outcome === 'attached') expect(current.events[0]?.marker, 'attached: events retained').toBe('held event')
      }
      await research.stopRun(current)
      await work
      const startsBeforeSync = startCount
      research.syncActiveRuns([current])
      for (let i = 0; i < 10; i++) await setImmediate()
      expect(startCount, `${outcome}: user-stopped run never restarts`).toBe(startsBeforeSync)
      if (outcome === 'attached') {
        const convo = store.conversations.value.find((item) => item.id === convoId)
        convo.settings.model = 'current-model'
        await research.retryPreparation(current, convo)
        expect(preparationModel, 'retried preparation: current model sent').toBe('current-model')
      }
      current = null
    }
    streamFailure = true
    streamCount = 0
    const startsBeforeError = startCount
    await store.importData({ conversations: [], runs: [{ id: 'network-error', convoId, serverId: 'network-error', status: 'running', phase: 'research', events: [], input: {}, prepared: { brief: {} }, settings: {}, createdAt: Date.now() }] })
    await nextTick()
    current = store.runById('network-error')
    await store.persistNow()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    work = research.tailRun(current)
    for (const [index, delay] of [500, 1000, 2000, 4000].entries()) {
      for (let i = 0; i < 100 && streamCount < index + 1; i++) await Promise.resolve()
      await vi.advanceTimersByTimeAsync(delay)
    }
    await work
    expect(current.status, 'connection error: eventually failed').toBe('error')
    expect(startCount, 'connection error: no replacement started').toBe(startsBeforeError)
    current = null
  } finally {
    if (current && response) response.resolve(Response.json({ id: current.serverId, outcome: 'attached', status: 'running', phase: 'research' }))
    for (let i = 0; i < 10 && current?.status === 'recovering'; i++) await setImmediate()
    if (current && ['starting', 'running', 'recovering'].includes(current.status)) await research.stopRun(current)
    if (vi.isFakeTimers()) await vi.advanceTimersByTimeAsync(10000)
    if (work) await work
    vi.useRealTimers()
    db.close()
    restore()
  }
})

// RESF-5
test('research streams replay from their last position and exhaust retry delays', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { setImmediate } = await import('node:timers/promises')
  const encoder = new TextEncoder()
  const encode = (events) => encoder.encode(events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(''))
  let mode, requests
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'DELETE') return Response.json({})
    if (!url.includes('/stream?')) throw new Error(`Unexpected request ${url}`)
    requests.push(url)
    if (mode === 'retry') return Response.json({ detail: 'unavailable' }, { status: 500 })
    if (mode === 'handler failure') return new Response(encode([{ kind: 'source', seq: 1, marker: 'before' }, null, { kind: 'source', seq: 2, marker: 'after' }]))
    const events = mode === 'gaps'
      ? [{ kind: 'source', seq: 1, marker: 'one' }, { kind: 'source', seq: 4, marker: 'four' }]
      : [{ kind: 'source', marker: 'first' }, { kind: 'source', marker: 'second' }]
    if (requests.length === 1) {
      let delivered = false
      return new Response(new ReadableStream({
        pull(controller) {
          if (!delivered) { controller.enqueue(encode(events)); delivered = true }
          else controller.error(new Error('connection dropped'))
        },
      }))
    }
    const replay = mode === 'gaps' ? [...events, { kind: 'source', seq: 5, marker: 'five' }] : [{ kind: 'source', marker: 'third' }]
    return new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(encode(replay))
        init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true })
      },
    }))
  }
  let current, work
  try {
    await store.initStore()
    const convoId = store.createConversation().id
    await nextTick()
    await store.persistNow()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    for (const name of ['gaps', 'unsequenced']) {
      mode = name
      requests = []
      const id = `stream-${name}`
      await store.importData({ conversations: [], runs: [{ id, convoId, serverId: id, status: 'running', phase: 'research', events: [], input: {}, prepared: { brief: {} }, settings: {}, createdAt: Date.now() }] })
      await nextTick()
      current = store.runById(id)
      await store.persistNow()
      work = research.tailRun(current)
      for (let i = 0; i < 100 && current.events.length < 2; i++) await setImmediate()
      expect(current.events.length, `${name}: initial events received`).toBe(2)
      await vi.advanceTimersByTimeAsync(500)
      for (let i = 0; i < 100 && requests.length < 2; i++) await setImmediate()
      expect(requests.length, `${name}: reconnected`).toBe(2)
      expect(new URL(requests[1], 'http://local').searchParams.get('after'), `${name}: replay cursor`).toBe(name === 'gaps' ? '4' : '2')
      for (let i = 0; i < 20; i++) await Promise.resolve()
      await research.stopRun(current)
      await work
      expect(current.events.map((event) => event.marker).join(','), `${name}: ordered events without replay duplicates`).toBe(name === 'gaps' ? 'one,four,five' : 'first,second,third')
      current = null
    }
    for (const name of ['retry', 'handler failure']) {
      mode = name
      requests = []
      const id = `stream-${name}`
      await store.importData({ conversations: [], runs: [{ id, convoId, serverId: id, status: 'running', phase: 'research', events: [], input: {}, prepared: { brief: {} }, settings: {}, createdAt: Date.now() }] })
      await nextTick()
      current = store.runById(id)
      await store.persistNow()
      work = research.tailRun(current)
      const requestTimes = []
      for (let elapsed = 0; elapsed < 60000 && current.status === 'running'; elapsed += 250) {
        for (let i = 0; i < 10; i++) await setImmediate()
        while (requestTimes.length < requests.length) requestTimes.push(elapsed)
        await vi.advanceTimersByTimeAsync(250)
      }
      expect(current.status, `${name}: retries end in failure`).toBe('error')
      await work
      const count = requests.length
      expect(count, `${name}: stream retried`).toBeGreaterThan(1)
      await vi.advanceTimersByTimeAsync(10000)
      expect(requests.length, `${name}: retries stop`).toBe(count)
      if (name === 'retry') {
        const delays = requestTimes.slice(1).map((time, index) => time - requestTimes[index])
        expect(delays.length, 'retry: multiple waits').toBeGreaterThan(1)
        for (let i = 1; i < delays.length; i++) expect(delays[i], `retry: wait ${i + 1} grows`).toBeGreaterThan(delays[i - 1])
      } else {
        expect(current.error, 'handler failure: error reported').toBeTruthy()
        expect(current.events.map((event) => event.marker), 'handler failure: later event not applied').toEqual(['before'])
      }
      current = null
    }
  } finally {
    if (current && ['starting', 'running', 'recovering'].includes(current.status)) await research.stopRun(current)
    if (vi.isFakeTimers()) await vi.advanceTimersByTimeAsync(10000)
    if (work) await work
    vi.useRealTimers()
    db.close()
    restore()
  }
})

// RESF-6
test('research progress flushes on stop and hide and retry replaces old events', async () => {
  const restore = freshResearchBrowser()
  const previousDocument = globalThis.document
  const previousListener = globalThis.addEventListener
  const doc = new EventTarget()
  const windowEvents = new EventTarget()
  doc.visibilityState = 'hidden'
  doc.documentElement = { style: {}, classList: { toggle() {} } }
  globalThis.document = doc
  globalThis.addEventListener = windowEvents.addEventListener.bind(windowEvents)
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  let research = await import('../src/research/coordinator.js')
  const databases = [db]
  const { setImmediate } = await import('node:timers/promises')
  const encoder = new TextEncoder()
  let attempt = 'old', streams = 0, streamController
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'DELETE') return Response.json({})
    if (url === '/api/research') {
      const body = JSON.parse(init.body)
      return Response.json({ id: body.id, outcome: 'created', status: 'running', phase: 'research' })
    }
    if (url.includes('/stream?')) {
      streams++
      const events = attempt === 'old'
        ? [{ kind: 'source', seq: 1, marker: 'first' }, { kind: 'source', seq: 2, marker: 'second' }, { kind: 'source', seq: 2, marker: 'second' }]
        : [{ kind: 'source', seq: 1, marker: 'new' }]
      return new Response(new ReadableStream({
        start(controller) {
          streamController = controller
          controller.enqueue(encoder.encode(events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('')))
        },
      }))
    }
    throw new Error(`Unexpected request ${url}`)
  }
  let current, work
  try {
    await store.initStore()
    const convoId = store.createConversation().id
    await nextTick()
    await store.persistNow()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    for (const action of ['stop', 'hide']) {
      const id = `progress-${action}`
      await store.importData({ conversations: [], runs: [{ id, convoId, serverId: id, status: 'running', phase: 'research', events: [], input: {}, prepared: { brief: { objective: 'retry', questions: [] } }, settings: { model: 'test' }, createdAt: Date.now() }] })
      await nextTick()
      current = store.runById(id)
      await store.persistNow()
      const before = streams
      work = research.tailRun(current)
      for (let i = 0; i < 100 && streams === before; i++) await setImmediate()
      for (let i = 0; i < 30; i++) await Promise.resolve()
      expect(current.events.length, `${action}: events pending before flush`).toBe(0)
      if (action === 'stop') {
        await research.stopRun(current)
      } else {
        doc.dispatchEvent(new Event('visibilitychange'))
        await nextTick()
        await store.persistNow()
      }
      expect(current.events.map((event) => event.marker).join(','), `${action}: events flushed once in order`).toBe('first,second')
      const saved = await db.runEvents.where('runId').equals(id).toArray()
      expect(saved.map((event) => event.marker).join(','), `${action}: events persisted in order`).toBe('first,second')
      if (action === 'hide') await research.stopRun(current)
      streamController.error(new DOMException('aborted', 'AbortError'))
      await work
      streamController = null
      current = null
    }
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    databases.push(db)
    research = await import('../src/research/coordinator.js')
    await store.initStore()
    for (const action of ['stop', 'hide']) {
      const run = store.runById(`progress-${action}`)
      expect(run.events.map((event) => event.marker).join(','), `${action}: events survive reload`).toBe('first,second')
    }
    current = store.runById('progress-stop')
    attempt = 'new'
    const before = streams
    await research.retryRun(current)
    for (let i = 0; i < 100 && streams === before; i++) await setImmediate()
    for (let i = 0; i < 30; i++) await Promise.resolve()
    await research.stopRun(current)
    streamController.error(new DOMException('aborted', 'AbortError'))
    streamController = null
    expect(current.events.map((event) => event.marker).join(','), 'retry: old events replaced by new attempt').toBe('new')
    expect((await db.runEvents.where('runId').equals(current.id).toArray()).map((event) => event.marker).join(','), 'retry: stored old events replaced').toBe('new')
    current = null
  } finally {
    if (current?.status === 'running') await research.stopRun(current)
    if (streamController) streamController.error(new DOMException('aborted', 'AbortError'))
    if (work) await work
    vi.useRealTimers()
    for (const database of databases) database.close()
    if (previousDocument === undefined) delete globalThis.document
    else globalThis.document = previousDocument
    if (previousListener === undefined) delete globalThis.addEventListener
    else globalThis.addEventListener = previousListener
    restore()
  }
})

// RESF-7
test('research settlement saves one report and spend before acknowledgement', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { setImmediate } = await import('node:timers/promises')
  const { notifications } = await import('../src/utils/notify.js')
  let failedRun
  let resultStatus = 'done', staleMode = false, newerStreams = 0, finalStreamMode = ''
  let otherDb, otherRun, otherResearch
  const acknowledgements = []
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/research') {
      const body = JSON.parse(init.body)
      if (staleMode) return Response.json({ id: 'new-attempt', outcome: 'created', status: 'running', phase: 'research' })
      return Response.json({
        id: body.id, outcome: 'attached', status: resultStatus, phase: 'finished',
        payload: { name: 'sentinel', summary: 'summary sentinel', report: { text: 'report body sentinel' } },
        spend: { usd: 0.5, models: { 'research-model': { calls: 1, input: 10, usd: 0.5 } } },
      })
    }
    if (init.method === 'DELETE') return Response.json({})
    if (finalStreamMode && url.includes('/stream?')) {
      if (finalStreamMode === 'failed save') failedRun.unsavable = () => {}
      const model = finalStreamMode === 'failed save' ? 'failed-save-model' : 'finished-model'
      const frame = { kind: 'final', status: 'done', phase: 'finished', payload: { name: 'finished', summary: 'finished summary', report: { text: 'finished report' } }, spend: { models: { [model]: { calls: 1, usd: 1 } } } }
      return new Response(`data: ${JSON.stringify(frame)}\n\n`)
    }
    if (staleMode && url.includes('/old-attempt/stream')) {
      const frame = { kind: 'final', status: 'done', phase: 'finished', payload: { name: 'old', summary: 'old summary', report: { text: 'old report' } }, spend: { models: { 'stale-model': { calls: 1, usd: 9 } } } }
      return new Response(`data: ${JSON.stringify(frame)}\n\n`)
    }
    if (staleMode && url.includes('/new-attempt/stream')) {
      newerStreams++
      return new Response(new ReadableStream({
        start(controller) { init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true }) },
      }))
    }
    if (url.endsWith('/ack')) {
      const run = await db.runs.get(url.split('/').at(-2))
      const report = run?.reportDocId && await db.docs.get(run.reportDocId)
      const reply = run?.resultMessageId && await db.messages.get(run.resultMessageId)
      const usage = await db.usage.get([new Date().toISOString().slice(0, 10), 'research-model', 'research'])
      acknowledgements.push({ run, report, reply, usage })
      if (acknowledgements.length === 1) return new Response(null, { status: 503 })
      return new Response(null, { status: 404 })
    }
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    const id = store.createConversation().id
    await nextTick()
    const convo = store.conversations.value.find((item) => item.id === id)
    convo.title = 'research settlement'
    convo.messages.push({ id: 'research-prompt', role: 'user', content: 'prompt', createdAt: 1 }, { id: 'research-reply', role: 'assistant', content: '', createdAt: 2 })
    const run = store.createRun(convo, 'research-prompt', 'research-reply', {}, { brief: { objective: 'objective', questions: [] } }, { model: 'test-model' })
    await nextTick()
    await store.persistNow()
    const cases = [
      ['duplicate finish and acknowledgement', async () => {
        await research.startRun(run)
        expect(run.status, `finish: run is done (${run.error})`).toBe('done')
        expect(acknowledgements[0].run?.status, 'save before ack: terminal run in database').toBe('done')
        expect(acknowledgements[0].report?.text.includes('report body sentinel'), 'save before ack: report in database').toBe(true)
        expect(acknowledgements[0].reply?.content, 'save before ack: reply in database').toBe('summary sentinel')
        expect(acknowledgements[0].usage?.calls, 'save before ack: spend in ledger').toBe(1)
        expect(acknowledgements.length, 'ack: attempted after settlement').toBe(1)
        expect(run.ackPending, 'ack failure: retry remains pending').toBe(true)
        research.syncActiveRuns([run])
        for (let i = 0; i < 100 && (acknowledgements.length < 2 || run.ackPending); i++) await setImmediate()
        expect(acknowledgements.length, 'ack retry: attempted again').toBe(2)
        expect(run.ackPending, 'ack 404: confirmed').toBeUndefined()
        const firstDoc = run.reportDocId
        await research.startRun(run)
        await nextTick()
        await store.persistNow()
        expect(run.reportDocId, 'duplicate finish: same report remains').toBe(firstDoc)
        expect((await db.docs.toArray()).filter((doc) => doc.source?.runId === run.id).length, 'duplicate finish: one report').toBe(1)
        const usage = await db.usage.get([new Date().toISOString().slice(0, 10), 'research-model', 'research'])
        expect(usage?.calls, 'duplicate finish: spend counted once').toBe(1)
        expect(usage?.usd, 'duplicate finish: amount counted once').toBe(0.5)
        expect((await db.messages.get('research-reply'))?.content, 'duplicate finish: reply retained').toBe('summary sentinel')

      }],
      ['partial', async () => {
        resultStatus = 'partial'
        const secondId = store.createConversation().id
        await nextTick()
        const second = store.conversations.value.find((item) => item.id === secondId)
        second.messages.push({ id: 'partial-prompt', role: 'user', content: 'prompt', createdAt: 3 }, { id: 'partial-reply', role: 'assistant', content: '', createdAt: 4 })
        const partial = store.createRun(second, 'partial-prompt', 'partial-reply', {}, { brief: { objective: 'partial', questions: [] } }, { model: 'test-model' })
        await nextTick()
        await store.persistNow()
        await research.startRun(partial)
        expect(partial.reportDocId, 'partial: report created').toBeTruthy()
        const report = await db.docs.get(partial.reportDocId)
        expect(partial.status, 'partial: terminal state retained').toBe('partial')
        expect(report?.text.includes('summary sentinel'), 'partial: completion summary saved').toBe(true)
        expect(report?.text.indexOf('summary sentinel'), 'partial: summary before report body').toBeLessThan(report?.text.indexOf('report body sentinel'))
        expect((await db.messages.get('partial-reply'))?.content, 'partial: chat reply saved').toBe('summary sentinel')

      }],
      ['cleared error', async () => {
        finalStreamMode = 'clear error'
        const errorId = store.createConversation().id
        await nextTick()
        const errorConvo = store.conversations.value.find((item) => item.id === errorId)
        errorConvo.messages.push({ id: 'error-reply', role: 'assistant', content: '', createdAt: Date.now() })
        const errorRun = store.createRun(errorConvo, 'error-prompt', 'error-reply', {}, { brief: {} }, { model: 'test-model' })
        errorRun.status = 'running'
        errorRun.error = 'earlier error'
        await nextTick()
        await store.persistNow()
        await research.tailRun(errorRun)
        expect(errorRun.status, 'cleared error: run finished').toBe('done')
        expect(errorRun.error, 'cleared error: previous error removed').toBeNull()
        expect((await db.runs.get(errorRun.id))?.error, 'cleared error: removal saved').toBeNull()
        finalStreamMode = ''

      }],
      ['failed save', async () => {
        finalStreamMode = 'failed save'
        const failedId = store.createConversation().id
        await nextTick()
        const failedConvo = store.conversations.value.find((item) => item.id === failedId)
        failedConvo.messages.push({ id: 'failed-save-normal-reply', role: 'assistant', content: '', createdAt: Date.now() })
        failedRun = store.createRun(failedConvo, 'failed-save-prompt', 'failed-save-normal-reply', {}, { brief: {} }, { model: 'test-model' })
        failedRun.status = 'running'
        await nextTick()
        await store.persistNow()
        const acknowledgementsBefore = acknowledgements.length
        try {
          await research.tailRun(failedRun)
          const day = new Date().toISOString().slice(0, 10)
          expect(acknowledgements.length, 'failed save: no acknowledgement').toBe(acknowledgementsBefore)
          expect(notifications.value.some((notice) => notice.key === 'storage'), 'failed save: storage notice').toBe(true)
          expect((await db.runs.get(failedRun.id))?.status, 'failed save: terminal run not stored').toBe('running')
          expect(await db.usage.get([day, 'failed-save-model', 'research']), 'failed save: cost not stored').toBeUndefined()
        } finally {
          delete failedRun.unsavable
          finalStreamMode = ''
        }
      }],
      ['older attempt', async () => {
        staleMode = true
        await store.importData({ conversations: [], runs: [{ id: 'stale-run', convoId: id, serverId: 'old-attempt', status: 'running', phase: 'research', events: [], input: {}, prepared: { brief: { objective: 'retry', questions: [] } }, settings: { model: 'test-model' }, createdAt: Date.now() }] })
        await nextTick()
        await store.persistNow()
        const stale = store.runById('stale-run')
        vi.resetModules()
        const otherStore = await import('../src/state/store.js')
        otherDb = (await import('../src/state/db.js')).db
        otherResearch = await import('../src/research/coordinator.js')
        await otherStore.initStore()
        otherRun = otherStore.runById('stale-run')
        await otherResearch.retryRun(otherRun)
        for (let i = 0; i < 100 && !newerStreams; i++) await setImmediate()
        expect(newerStreams, 'older attempt: newer attempt started').toBe(1)
        await nextTick()
        await otherStore.persistNow()
        expect(otherRun.serverId, 'older attempt: newer in-memory id').toBe('new-attempt')
        expect((await db.runs.get('stale-run'))?.serverId, 'older attempt: newer attempt stored').toBe('new-attempt')
        const staleTail = research.tailRun(stale)
        for (let i = 0; i < 100 && stale.serverId !== 'new-attempt'; i++) await setImmediate()
        await research.stopRun(stale)
        await staleTail
        expect(stale.serverId, 'older attempt: adopted newer attempt').toBe('new-attempt')
        expect((await db.runs.get('stale-run'))?.serverId, 'older attempt: cannot replace newer attempt').toBe('new-attempt')
        expect((await db.docs.toArray()).some((doc) => doc.source?.runId === 'stale-run'), 'older attempt: no stale report committed').toBe(false)
        const staleUsage = await db.usage.get([new Date().toISOString().slice(0, 10), 'stale-model', 'research'])
        expect(staleUsage, 'older attempt: no stale spend committed').toBeUndefined()
        await otherResearch.stopRun(otherRun)
        otherRun = null
      }],
    ]
    for (const [name, runCase] of cases) {
      try { await runCase() } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }) }
    }
  } finally {
    if (otherRun?.status === 'running') await otherResearch.stopRun(otherRun)
    otherDb?.close()
    db.close()
    restore()
  }
})

// RESF-7
test('failed research settlement stays hidden', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { recordUsage, usageDays } = await import('../src/state/usage.js')
  const { notifications } = await import('../src/utils/notify.js')
  let message, mode, model, streams, acknowledgements
  globalThis.fetch = async (url) => {
    if (url.endsWith('/ack')) { acknowledgements++; return new Response(null, { status: 404 }) }
    if (url.includes('/stream?')) {
      streams++
      const frame = { kind: 'final', status: 'done', phase: 'finished', payload: { name: 'finished', summary: 'finished summary', report: { text: 'finished report' } }, spend: { calls: 1, usd: 0.2, models: { [model]: { calls: 1, usd: 0.2 } } } }
      const tick = { kind: 'tick', phase: 'research', spend: { calls: 1, usd: 0.07 } }
      const bytes = new TextEncoder().encode(`${mode === 'reset' ? `data: ${JSON.stringify(tick)}\n\n` : ''}data: ${JSON.stringify(frame)}\n\n`)
      if (streams > 1) {
        delete message.unsavable
        return new Response(bytes)
      }
      message.unsavable = () => {}
      if (mode === 'clean') return new Response(bytes)
      return new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(bytes)
          setTimeout(() => controller.error(new Error('connection reset')), 10)
        },
      }))
    }
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    for (mode of ['clean', 'reset']) {
      streams = acknowledgements = 0
      model = `failed-save-${mode}`
      const id = store.createConversation().id
      await nextTick()
      const convo = store.conversations.value.find((item) => item.id === id)
      convo.messages.push({ id: `failed-save-reply-${mode}`, role: 'assistant', content: 'original reply', createdAt: Date.now() })
      message = convo.messages.at(-1)
      const run = store.createRun(convo, 'failed-save-prompt', message.id, {}, { brief: {} }, { model: 'test-model' })
      run.status = 'running'
      run.phase = 'research'
      const priorSpend = mode === 'clean' ? null : { calls: 1, usd: 0.07 }
      run.spend = mode === 'clean' ? null : { calls: 1, usd: 0.04 }
      await nextTick()
      await store.persistNow()
      if (mode === 'clean') recordUsage('research', { model, calls: 1, usd: 0.1 })
      const retainedCost = mode === 'clean' ? 0.2 : 0.1
      let concurrentCharges = 0
      const unwatch = watch(() => run.status, (status) => {
        if (status === 'done' && !concurrentCharges++) recordUsage('research', { model, calls: 1, usd: 0.1 })
      }, { flush: 'post' })
      try {
        await research.tailRun(run)
        const day = new Date().toISOString().slice(0, 10)
        expect.soft(streams, `${mode}: failed final opens no second stream`).toBe(1)
        expect.soft(acknowledgements, `${mode}: failed final sends no acknowledgement`).toBe(0)
        expect.soft(run.status, `${mode}: terminal run not shown`).toBe('running')
        expect.soft(run.phase, `${mode}: phase restored`).toBe('research')
        expect.soft(run.payload, `${mode}: payload restored`).toBeNull()
        expect.soft(run.spend, `${mode}: badge spend restored`).toEqual(priorSpend)
        expect.soft(run.reportDocId, `${mode}: report not shown`).toBeFalsy()
        expect.soft(run.spendLedgered, `${mode}: spend not marked saved`).toBe(false)
        expect.soft(run.ackPending, `${mode}: no acknowledgement pending`).toBeUndefined()
        expect.soft(message.content, `${mode}: reply restored`).toBe('original reply')
        expect.soft(message.docId, `${mode}: reply has no report`).toBeUndefined()
        expect.soft(convo.docIds, `${mode}: conversation has no report`).toEqual([])
        expect.soft(store.docs.value.some((doc) => doc.source?.runId === run.id), `${mode}: report removed`).toBe(false)
        expect.soft(concurrentCharges, `${mode}: concurrent cost posted`).toBe(1)
        expect.soft(usageDays()[day]?.[model]?.research.usd, `${mode}: prior and concurrent cost retained`).toBe(retainedCost)
        expect.soft(notifications.value.some((notice) => notice.key === 'storage'), `${mode}: storage notice`).toBe(true)
        expect.soft((await db.runs.get(run.id))?.status, `${mode}: terminal write rolled back`).toBe('running')
        delete message.unsavable
        await nextTick()
        await store.persistNow()
        expect.soft((await db.runs.get(run.id))?.spend, `${mode}: failed badge cost not saved on later flush`).toEqual(priorSpend)
        expect.soft((await db.usage.get([day, model, 'research']))?.usd, `${mode}: prior and concurrent cost saved`).toBe(retainedCost)
        expect.soft((await db.docs.toArray()).some((doc) => doc.source?.runId === run.id), `${mode}: report not saved on later flush`).toBe(false)
      } finally {
        unwatch()
        delete message.unsavable
      }
    }
  } finally {
    if (message) delete message.unsavable
    db.close()
    restore()
  }
})
// RESF-8
test('startRun claims and acknowledges a terminal retry successor', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const acknowledgements = []
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/research' && init.method === 'POST') {
      return Response.json({ id: 'new-attempt', outcome: 'created', status: 'done', phase: 'finished', payload: { name: 'settled', summary: 'settled', report: { text: 'settled' } }, spend: { usd: 0.5, models: {} } })
    }
    if (url.endsWith('/ack')) {
      acknowledgements.push(url.split('/').at(-2))
      return new Response(null, { status: 404 })
    }
    if (init.method === 'DELETE') return Response.json({})
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    const id = store.createConversation().id
    await nextTick()
    await store.importData({ conversations: [], runs: [{ id: 'retry-run', convoId: id, serverId: 'old-attempt', status: 'starting', retryFailed: true, phase: '', events: [], input: {}, prepared: { brief: { objective: 'retry', questions: [] } }, answers: {}, settings: { model: 'test-model' }, createdAt: Date.now() }] })
    const run = store.runById('retry-run')
    await nextTick()
    await store.persistNow()
    expect(await research.startRun(run), 'start: terminal successor accepted').toBe(true)
    expect(run.serverId, 'successor claimed in memory').toBe('new-attempt')
    expect((await db.runs.get(run.id))?.serverId, 'successor claimed durably').toBe('new-attempt')
    expect(run.status, 'successor settled').toBe('done')
    expect(acknowledgements, 'ack targeted at successor').toEqual(['new-attempt'])
  } finally {
    db.close()
    restore()
  }
})

// RESF-9
test('a cancelled successor start discards only the attempt this request created', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { setImmediate } = await import('node:timers/promises')
  const discarded = []
  try {
    await store.initStore()
    for (const { outcome, attemptId, expectDiscarded } of [
      { outcome: 'created', attemptId: 'created-successor', expectDiscarded: true },
      { outcome: 'already_running', attemptId: 'claimed-successor', expectDiscarded: false },
    ]) {
      const lateStart = Promise.withResolvers()
      let starts = 0
      globalThis.fetch = async (url, init = {}) => {
        if (url === '/api/research' && init.method === 'POST') { starts++; return lateStart.promise }
        if (init.method === 'DELETE') { discarded.push(url.split('/').at(-1)); return Response.json({}) }
        throw new Error(`Unexpected request ${url}`)
      }
      const id = store.createConversation().id
      await nextTick()
      await store.importData({ conversations: [], runs: [{ id: `cancel-${outcome}`, convoId: id, serverId: 'old-attempt', status: 'starting', retryFailed: true, phase: '', events: [], input: {}, prepared: { brief: { objective: 'cancel', questions: [] } }, answers: {}, settings: { model: 'test-model' }, createdAt: Date.now() }] })
      const run = store.runById(`cancel-${outcome}`)
      await nextTick()
      await store.persistNow()
      const work = research.startRun(run)
      for (let i = 0; i < 100 && !starts; i++) await setImmediate()
      const stopping = research.stopRun(run)
      lateStart.resolve(Response.json({ id: attemptId, outcome, status: 'running', phase: 'research' }))
      await work
      await stopping
      expect(run.status, `${outcome}: cancelled successor stays cancelled`).toBe('cancelled')
      if (expectDiscarded) {
        expect(discarded, `${outcome}: created successor discarded`).toContain(attemptId)
      } else {
        expect(discarded, `${outcome}: attempt NOT in discarded`).not.toContain(attemptId)
      }
    }
  } finally {
    db.close()
    restore()
  }
})

// RESF-9
test('tailRun recovery discards a successor created during Stop', async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const research = await import('../src/research/coordinator.js')
  const { setImmediate } = await import('node:timers/promises')
  const discarded = []
  const lateStart = Promise.withResolvers()
  let starts = 0
  globalThis.fetch = async (url, init = {}) => {
    if (url === '/api/research' && init.method === 'POST') { starts++; return lateStart.promise }
    if (url.includes('/stream?')) return Response.json({ detail: { code: 'no_such_run', message: 'missing' } }, { status: 404 })
    if (init.method === 'DELETE') { discarded.push(url.split('/').at(-1)); return Response.json({}) }
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    const id = store.createConversation().id
    await nextTick()
    await store.importData({ conversations: [], runs: [{ id: 'recover-run', convoId: id, serverId: 'old-attempt', status: 'running', phase: 'gathering', events: [], input: {}, prepared: { brief: { objective: 'recover', questions: [] } }, answers: {}, settings: { model: 'test-model' }, checkpoint: {}, createdAt: Date.now(), updatedAt: Date.now() }] })
    const run = store.runById('recover-run')
    await nextTick()
    await store.persistNow()
    const work = research.tailRun(run)
    for (let i = 0; i < 100 && !starts; i++) await setImmediate()
    expect(starts, 'recovery: successor start request issued').toBe(1)
    const stopping = research.stopRun(run)
    lateStart.resolve(Response.json({ id: 'recovered-successor', outcome: 'created', status: 'running', phase: 'research' }))
    await work
    await stopping
    expect(run.status, 'recovery: run stays cancelled').toBe('cancelled')
    expect(discarded, 'recovery: created successor discarded').toContain('recovered-successor')
  } finally {
    lateStart.resolve(Response.json({ id: 'recovered-successor', outcome: 'created', status: 'running', phase: 'research' }))
    db.close()
    restore()
  }
})

// RESF-10
test("a resolved answer converts the run's research turn back to chat by its ids", async () => {
  const restore = freshResearchBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const { useStreamOrchestration } = await import('../src/research/orchestration.js')
  const { setImmediate } = await import('node:timers/promises')
  let chatCount = 0
  globalThis.fetch = async (url) => {
    if (url === '/api/chat') { chatCount++; return new Response('data: {"text":"direct answer"}\n\ndata: {"done":true}\n\n') }
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    const id = store.createConversation().id
    await nextTick()
    const convo = store.conversations.value.find((item) => item.id === id)
    convo.mode = 'research'
    convo.messages.push({ id: 'question', role: 'user', content: 'question', mode: 'research', createdAt: 1 })
    convo.messages.push({ id: 'reply', role: 'assistant', content: '', mode: 'research', createdAt: 2 })
    convo.messages.push({ id: 'extra', role: 'user', content: 'second turn', mode: 'research', createdAt: 3 })
    const userMsg = convo.messages.find((m) => m.id === 'question')
    const extra = convo.messages.find((m) => m.id === 'extra')
    const run = store.createRun(convo, 'question', 'reply', {}, { brief: { objective: 'retry', questions: [] } }, { model: 'test-model' })
    userMsg.runId = run.id
    convo.messages.find((m) => m.id === 'reply').runId = run.id
    const staleRun = store.createRun(convo, 'question-other', 'reply-other', {}, { brief: { objective: 'stale', questions: [] } }, { model: 'test-model' })
    staleRun.convoId = 'other-conversation'
    await nextTick()
    const orchestration = useStreamOrchestration()
    orchestration.answerTurn(run)
    orchestration.answerTurn(run)
    orchestration.answerTurn(staleRun)
    for (let i = 0; i < 100 && !convo.messages.some((m) => m.content === 'direct answer'); i++) await setImmediate()
    expect(convo.messages.filter((m) => m.role === 'assistant' && m.content === 'direct answer').length, 'answer: exactly one new assistant message').toBe(1)
    expect(store.runById(run.id), 'answer: run removed').toBeNull()
    expect(store.runById(staleRun.id), 'stale run: another conversation untouched').not.toBeNull()
    expect(convo.messages.find((m) => m.id === 'reply'), 'answer: placeholder removed').toBeUndefined()
    expect(userMsg.mode, "answer: the run's question converts").toBe('chat')
    expect(userMsg.runId, 'answer: run link cleared').toBeUndefined()
    expect(extra.mode, 'extra turn after the placeholder stays research').toBe('research')
    expect(chatCount, 'stale run: no chat completion started').toBe(1)
  } finally {
    db.close()
    restore()
  }
})
