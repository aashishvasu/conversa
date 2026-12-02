import Dexie from 'dexie'
import { IDBFactory, IDBKeyRange } from 'fake-indexeddb'
import { nextTick } from 'vue'
import { expect, test, vi } from 'vitest'

function freshBrowser() {
  const previous = {
    indexedDB: globalThis.indexedDB,
    keyRange: globalThis.IDBKeyRange,
    dexieDB: Dexie.dependencies.indexedDB,
    dexieRange: Dexie.dependencies.IDBKeyRange,
    fetch: globalThis.fetch,
    storage: globalThis.localStorage,
    animation: globalThis.requestAnimationFrame,
    cancelAnimation: globalThis.cancelAnimationFrame,
  }
  globalThis.indexedDB = new IDBFactory()
  globalThis.IDBKeyRange = IDBKeyRange
  Dexie.dependencies.indexedDB = globalThis.indexedDB
  Dexie.dependencies.IDBKeyRange = IDBKeyRange
  globalThis.localStorage = { getItem: () => 'test-token', setItem() {}, removeItem() {} }
  globalThis.requestAnimationFrame = (fn) => { queueMicrotask(fn); return 1 }
  globalThis.cancelAnimationFrame = () => {}
  return () => {
    Dexie.dependencies.indexedDB = previous.dexieDB
    Dexie.dependencies.IDBKeyRange = previous.dexieRange
    for (const [key, value] of Object.entries({ indexedDB: previous.indexedDB, IDBKeyRange: previous.keyRange, localStorage: previous.storage, requestAnimationFrame: previous.animation, cancelAnimationFrame: previous.cancelAnimation })) {
      if (value === undefined) delete globalThis[key]
      else globalThis[key] = value
    }
    globalThis.fetch = previous.fetch
  }
}

function sse(frames) {
  return frames.map((frame) => `data: ${JSON.stringify(frame)}\n\n`).join('')
}

// FCHAT-1
test('streamed chat settles text, evidence, trace and endings', async () => {
  const restore = freshBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const { startTurn, cancelTurn, turnState } = await import('../src/chat/coordinator.js')
  let frames = []
  let hold = false
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'DELETE') return new Response(null, { status: 200 })
    if (url !== '/api/chat') throw new Error(`Unexpected request ${url}`)
    if (!hold) return new Response(sse(frames))
    return new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(sse(frames)))
        init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true })
      },
    }))
  }
  try {
    await store.initStore()
    const id = store.createConversation().id
    await nextTick()
    const convo = store.conversations.value.find((item) => item.id === id)
    convo.title = 'chat test'
    const settings = { use_memory: false }
    const send = async (name, data) => {
      const message = { id: `message-${name}`, role: 'assistant', content: '', turnId: `turn-${name}`, createdAt: Date.now() }
      convo.messages.push(message)
      await nextTick()
      const live = convo.messages.find((item) => item.id === message.id)
      frames = data
      await startTurn(convo, live, {}, settings)
      return live
    }
    const completed = await send('complete', [
      { text: 'alpha ' }, { text: 'beta' }, { think: 'one' }, { think: 'two' },
      { search: 'query' }, { think: 'three' },
      { results: [{ url: 'https://example.com/sentinel' }] },
      { tool: { id: 'tool-id', name: 'sentinel-tool', status: 'done' } },
      { artifact: { tool: 'sentinel-artifact', output: { text: 'evidence' } } }, { done: true },
    ])
    expect(completed.content, 'chunks: text in arrival order').toBe('alpha beta')
    expect(completed.turnId, 'completion: turn settled').toBeUndefined()
    expect(completed.generation.status, 'completion: status').toBe('completed')
    expect(completed.artifacts?.[0]?.output?.text, 'artifact: stored with reply').toBe('evidence')
    const trace = turnState(completed.id).trace
    const thinking = trace.filter((entry) => entry.type === 'thinking')
    expect(thinking.length, 'thinking: interrupted chunks form separate blocks').toBe(2)
    expect(thinking[0].text, 'thinking: consecutive chunks joined in order').toBe('onetwo')
    expect(thinking[1].text, 'thinking: after search remains separate').toBe('three')
    expect(trace.some((entry) => entry.type === 'search' && entry.text === 'query'), 'search: trace retained').toBe(true)
    expect(trace.some((entry) => entry.type === 'results' && entry.links.some((link) => link.url === 'https://example.com/sentinel')), 'search: links retained').toBe(true)
    expect(trace.some((entry) => entry.type === 'tool' && entry.text.includes('sentinel-tool')), 'tool: trace retained').toBe(true)
    for (const [name, error] of [['string', 'sentinel-string-error'], ['structured', { code: 'sentinel-code', message: 'sentinel-structured-error' }]]) {
      const reply = await send(name, [{ text: 'partial' }, { error, retryable: true }])
      expect(reply.content, `${name} error: text retained separately`).toBe('partial')
      expect(reply.generation.status, `${name} error: failed`).toBe('failed')
      expect(reply.generation.error.message, `${name} error: message retained`).toBe(name === 'string' ? 'sentinel-string-error' : 'sentinel-structured-error')
      expect(Object.hasOwn(reply.generation.error, 'retryable'), `${name} error: retryable not copied into the record`).toBe(false)
      expect(reply.turnId, `${name} error: settled`).toBeUndefined()
    }
    const limited = await send('limit', [{ text: 'limited' }, { done: true, finishReason: 'output_limit' }])
    expect(limited.content, 'output limit: text retained').toBe('limited')
    expect(limited.generation.status, 'output limit: distinct status').toBe('output_limit')
    expect(limited.generation.error, 'output limit: no failure').toBeNull()
    hold = true
    const message = { id: 'stop-message', role: 'assistant', content: '', turnId: 'stop-turn', createdAt: Date.now() }
    convo.messages.push(message)
    await nextTick()
    const live = convo.messages.find((item) => item.id === message.id)
    frames = [{ text: 'stopped partial' }]
    const pending = startTurn(convo, live, {}, settings)
    for (let i = 0; i < 100 && turnState(live.id)?.content !== 'stopped partial'; i++) await Promise.resolve()
    expect(turnState(live.id)?.content, 'stop: partial received before cancellation').toBe('stopped partial')
    await cancelTurn(convo, live)
    await pending
    expect(live.content, 'stop: partial text retained').toBe('stopped partial')
    expect(live.generation.status, 'stop: status').toBe('stopped')
    expect(live.turnId, 'stop: turn settled').toBeUndefined()
  } finally {
    db.close()
    restore()
  }
})

// FCHAT-2
test('pending replies replay, recover from a missing turn and survive reloads', async () => {
  const restore = freshBrowser()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  let chat = await import('../src/chat/coordinator.js')
  const openDbs = [db]
  let checkpointController
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'DELETE') return new Response(null, { status: 200 })
    if (url === '/api/chat' && init.method === 'POST') return new Response(sse([{ text: 'completed in other tab' }, { done: true }]))
    if (url.includes('forgotten') || url.includes('stale')) return Response.json({ detail: { code: 'no_such_turn' } }, { status: 404 })
    if (url.includes('checkpoint')) {
      return new Response(new ReadableStream({
        start(controller) {
          checkpointController = controller
          controller.enqueue(new TextEncoder().encode(sse([{ text: 'checkpoint text' }, { live: true }])))
          init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true })
        },
      }))
    }
    if (url.includes('replay')) return new Response(sse([{ text: 'complete ' }, { text: 'answer' }, { usage: { model: 'replay-model', input: 8, usd: 0.5 } }, { done: true }]))
    if (url.includes('unopened')) return new Response(sse([{ text: 'unopened settled' }, { done: true }]))
    throw new Error(`Unexpected request ${url}`)
  }
  const pending = (convo, id, text = '') => {
    convo.messages.push({ id: `message-${id}`, role: 'assistant', content: text, turnId: `turn-${id}`, createdAt: Date.now() })
    return convo.messages.at(-1)
  }
  try {
    await store.initStore()
    const originalId = store.createConversation().id
    await nextTick()
    const original = store.conversations.value.find((c) => c.id === originalId)
    original.title = 'replay conversation'
    original.createdAt = 10
    const replay = pending(original, 'replay', 'old partial')
    await nextTick()
    await store.persistNow()
    await chat.attachTurn(original, replay)
    await nextTick()
    await store.persistNow()
    expect(replay.content, 'replay: complete text replaces partial').toBe('complete answer')
    expect(replay.turnId, 'replay: settled').toBeUndefined()
    expect(original.usage?.input, 'replay: conversation usage counted once').toBe(8)
    const usage = await db.usage.get([new Date().toISOString().slice(0, 10), 'replay-model', 'chat'])
    expect(usage?.calls, 'replay: one ledger call').toBe(1)
    expect(usage?.input, 'replay: ledger tokens counted once').toBe(8)

    const forgotten = pending(original, 'forgotten', 'saved partial')
    await nextTick()
    await store.persistNow()
    await chat.attachTurn(original, forgotten)
    expect(forgotten.content, 'forgotten: saved partial retained').toBe('saved partial')
    expect(forgotten.generation?.status, 'forgotten: settled as stopped').toBe('stopped')
    expect(forgotten.turnId, 'forgotten: turn released').toBeUndefined()

    pending(original, 'unopened', 'old unopened partial')
    const newestId = store.createConversation().id
    await nextTick()
    const newest = store.conversations.value.find((c) => c.id === newestId)
    newest.title = 'newer conversation'
    newest.createdAt = 20
    await store.persistNow()
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    openDbs.push(db)
    chat = await import('../src/chat/coordinator.js')
    await store.initStore()
    const unopened = store.conversations.value.find((c) => c.id === originalId)
    expect(unopened.messages, 'unopened: conversation starts unloaded').toBeUndefined()
    await chat.syncPendingTurns()
    const openedReply = unopened.messages?.find((m) => m.id === 'message-unopened')
    expect(openedReply?.content, 'unopened: pending reply found and completed').toBe('unopened settled')
    expect(openedReply?.turnId, 'unopened: pending marker removed').toBeUndefined()

    const stale = pending(unopened, 'stale', 'stale partial')
    await nextTick()
    await store.persistNow()
    vi.resetModules()
    const otherStore = await import('../src/state/store.js')
    const otherDb = (await import('../src/state/db.js')).db
    openDbs.push(otherDb)
    await otherStore.initStore()
    const otherConvo = otherStore.conversations.value.find((c) => c.id === originalId)
    await otherStore.ensureLoaded(otherConvo)
    const otherMessage = otherConvo.messages.find((m) => m.id === stale.id)
    const otherChat = await import('../src/chat/coordinator.js')
    await otherChat.startTurn(otherConvo, otherMessage, {}, { use_memory: false })
    await nextTick()
    await otherStore.persistNow()
    await chat.attachTurn(unopened, stale)
    expect(stale.content, 'stale tab: adopts stored complete reply').toBe('completed in other tab')
    expect(stale.generation?.status, 'stale tab: adopts stored status').toBe('completed')
    expect(stale.turnId, 'stale tab: releases turn').toBeUndefined()

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const checkpoint = pending(unopened, 'checkpoint')
    await nextTick()
    await store.persistNow()
    const work = chat.attachTurn(unopened, checkpoint)
    for (let i = 0; i < 100 && chat.turnState(checkpoint.id)?.content !== 'checkpoint text'; i++) await Promise.resolve()
    expect(chat.turnState(checkpoint.id)?.content, 'checkpoint: stream is visible before tick').toBe('checkpoint text')
    await vi.advanceTimersByTimeAsync(chat.CHECKPOINT_MS)
    await nextTick()
    await store.persistNow()
    vi.resetModules()
    const reloadStore = await import('../src/state/store.js')
    const reloadDb = (await import('../src/state/db.js')).db
    openDbs.push(reloadDb)
    await reloadStore.initStore()
    const reloaded = reloadStore.conversations.value.find((c) => c.id === originalId)
    await reloadStore.ensureLoaded(reloaded)
    expect(reloaded.messages.find((m) => m.id === checkpoint.id)?.content, 'checkpoint: text survives reload during stream').toBe('checkpoint text')
    await chat.cancelTurn(unopened, checkpoint)
    await work
  } finally {
    if (checkpointController) {
      try { checkpointController.close() } catch {}
    }
    vi.useRealTimers()
    for (const connection of openDbs) connection.close()
    restore()
  }
})

// FCHAT-3
test('regeneration, deletion and editing change conversation history', async () => {
  const restore = freshBrowser()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const chat = await import('../src/chat/coordinator.js')
  const edit = await import('../src/chat/edit.js')
  const { useStreamOrchestration } = await import('../src/research/orchestration.js')
  const { setImmediate } = await import('node:timers/promises')
  const requests = []
  let testConvo, heldOld, heldDelete
  globalThis.fetch = async (url, init = {}) => {
    requests.push({ url, method: init.method })
    if (init.method === 'DELETE') return Response.json({})
    if (url === '/api/research/prepare') return Response.json({ action: 'brief', brief: { objective: 'objective', deliverable: 'report', scope: ['scope'], constraints: ['constraint'], questions: [{ question: 'question', reason: 'reason', default: 'default' }] } })
    if (url === '/api/chat') {
      const body = JSON.parse(init.body)
      if (body.turn_id.startsWith('held-')) {
        return new Response(new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(sse([{ text: 'live partial' }])))
            init.signal.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')), { once: true })
          },
        }))
      }
      return new Response(sse([{ text: 'new reply' }, { done: true }]))
    }
    throw new Error(`Unexpected request ${url}`)
  }
  try {
    await store.initStore()
    store.setGlobalSettings({ model: 'test-model', num_messages_to_send: 10, use_memory: false, use_recall: false, send_system_prompt: true })
    const orchestration = useStreamOrchestration()
    const id = store.createConversation().id
    await nextTick()
    const convo = store.conversations.value.find((item) => item.id === id)
    testConvo = convo
    convo.title = 'history test'
    await store.createImage({ id: 'shared-image', data: 'shared', media_type: 'image/png' })
    await store.createImage({ id: 'removed-image', data: 'removed', media_type: 'image/png' })
    convo.messages.push(
      { id: 'question', role: 'user', content: 'question', imageIds: ['shared-image'], createdAt: 1 },
      { id: 'old-reply', role: 'assistant', content: '', turnId: 'held-regenerate', imageIds: ['shared-image', 'removed-image'], createdAt: 2 },
      { id: 'later', role: 'user', content: 'later', createdAt: 3 },
      { id: 'later-pinned', role: 'user', content: 'pinned later', pinned: true, createdAt: 3 },
      { id: 'later-system', role: 'system', content: 'keep system', createdAt: 4 },
    )
    await nextTick()
    await store.persistNow()
    const old = convo.messages.find((m) => m.id === 'old-reply')
    heldOld = old
    const live = chat.startTurn(convo, old, {}, { use_memory: false })
    for (let i = 0; i < 100 && chat.turnState(old.id)?.content !== 'live partial'; i++) await Promise.resolve()
    expect(chat.turnState(old.id)?.content, 'regenerate: old reply is streaming').toBe('live partial')
    const hooks = { preparing: false, runActive: false, cancelTurn: chat.cancelTurn, releaseImages: store.releaseImages, removeRun: store.removeRun, routeResearch: orchestration.routeResearch, runCompletion: orchestration.runCompletion }
    await edit.regenerate(convo, old, hooks)
    expect(requests.some((request) => request.method === 'DELETE' && request.url.includes('held-regenerate')), 'regenerate: generating reply cancelled').toBe(true)
    await live
    for (let i = 0; i < 100 && !convo.messages.some((m) => m.content === 'new reply'); i++) await setImmediate()
    expect(convo.messages.some((m) => m.id === 'later'), 'regenerate: later message removed').toBe(false)
    expect(convo.messages.some((m) => m.id === 'later-pinned'), 'regenerate: later pinned message removed').toBe(false)
    expect(convo.messages.some((m) => m.id === 'old-reply'), 'regenerate: old reply removed').toBe(false)
    expect(convo.messages.some((m) => m.id === 'later-system'), 'regenerate: later system message retained').toBe(true)
    expect(convo.messages.some((m) => m.content === 'new reply'), 'regenerate: new chat reply started').toBe(true)
    await nextTick()
    await store.persistNow()
    expect(await db.images.get('removed-image'), 'regenerate: exclusive image released').toBeUndefined()
    expect((await db.images.get('shared-image'))?.data, 'regenerate: referenced image retained').toBe('shared')

    const question = convo.messages.find((m) => m.id === 'question')
    for (const guard of ['preparing', 'runActive']) {
      const count = requests.length
      const before = convo.messages.map((m) => m.id).join(',')
      await edit.regenerate(convo, question, { ...hooks, [guard]: true })
      expect(requests.length, `${guard}: no request`).toBe(count)
      expect(convo.messages.map((m) => m.id).join(','), `${guard}: history unchanged`).toBe(before)
    }
    convo.mode = 'research'
    const previousRun = store.createRun(convo, question.id, 'old-result', {}, { brief: { questions: [] } }, {})
    previousRun.status = 'cancelled'
    question.runId = previousRun.id
    await edit.regenerate(convo, question, hooks)
    for (let i = 0; i < 100 && (!question.runId || question.runId === previousRun.id); i++) await setImmediate()
    expect(requests.some((request) => request.url === '/api/research/prepare'), 'research regeneration: prepares new run').toBe(true)
    expect(store.runById(previousRun.id), 'research regeneration: previous run removed').toBeNull()
    expect(question.runId, 'research regeneration: new run id').not.toBe(previousRun.id)
    expect(store.runById(question.runId)?.convoId, 'research regeneration: linked run created').toBe(convo.id)

    await store.createImage({ id: 'deleted-image', data: 'deleted', media_type: 'image/png' })
    convo.messages.push({ id: 'deleting', role: 'assistant', content: '', turnId: 'held-delete', imageIds: ['deleted-image'], createdAt: 5 })
    const deleting = convo.messages.find((m) => m.id === 'deleting')
    heldDelete = deleting
    const deleteLive = chat.startTurn(convo, deleting, {}, { use_memory: false })
    for (let i = 0; i < 100 && chat.turnState(deleting.id)?.content !== 'live partial'; i++) await Promise.resolve()
    expect(chat.turnState(deleting.id)?.content, 'delete: reply is streaming').toBe('live partial')
    await edit.removeMessage(convo, deleting.id, { cancelTurn: chat.cancelTurn, releaseImages: store.releaseImages })
    expect(requests.some((request) => request.method === 'DELETE' && request.url.includes('held-delete')), 'delete: generating reply cancelled').toBe(true)
    await deleteLive
    await nextTick()
    await store.persistNow()
    expect(convo.messages.some((m) => m.id === deleting.id), 'delete: message removed').toBe(false)
    expect(await db.images.get('deleted-image'), 'delete: exclusive image released').toBeUndefined()

    const edited = { role: 'assistant', content: 'old', generation: { status: 'failed' }, artifacts: [{ tool: 'evidence' }] }
    edit.applyEdit(edited, { role: 'assistant', content: 'old' })
    expect(edited.generation?.status, 'unchanged edit: failure retained').toBe('failed')
    expect(edited.artifacts?.[0]?.tool, 'unchanged edit: artifact retained').toBe('evidence')
    edited.content = 'new'
    edit.applyEdit(edited, { role: 'assistant', content: 'old' })
    expect(edited.generation, 'changed edit: failure cleared').toBeUndefined()
    expect(edited.artifacts, 'changed edit: artifact cleared').toBeUndefined()
  } finally {
    for (const message of [heldOld, heldDelete]) if (message?.turnId) await chat.cancelTurn(testConvo, message)
    for (let i = 0; i < 10; i++) await setImmediate()
    db.close()
    restore()
  }
})
