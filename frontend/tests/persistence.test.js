import { setImmediate } from 'node:timers/promises'
import Dexie from 'dexie'
import { IDBFactory, IDBKeyRange } from 'fake-indexeddb'
import { nextTick } from 'vue'
import { expect, test, vi } from 'vitest'

function freshDatabase() {
  const previousIndexedDB = globalThis.indexedDB
  const previousKeyRange = globalThis.IDBKeyRange
  const previousDexieIndexedDB = Dexie.dependencies.indexedDB
  const previousDexieKeyRange = Dexie.dependencies.IDBKeyRange
  globalThis.indexedDB = new IDBFactory()
  globalThis.IDBKeyRange = IDBKeyRange
  Dexie.dependencies.indexedDB = globalThis.indexedDB
  Dexie.dependencies.IDBKeyRange = IDBKeyRange
  return () => {
    Dexie.dependencies.indexedDB = previousDexieIndexedDB
    Dexie.dependencies.IDBKeyRange = previousDexieKeyRange
    if (previousIndexedDB === undefined) delete globalThis.indexedDB
    else globalThis.indexedDB = previousIndexedDB
    if (previousKeyRange === undefined) delete globalThis.IDBKeyRange
    else globalThis.IDBKeyRange = previousKeyRange
  }
}

// PER-8
test('last activity advances on message addition and reply settlement, not title edits', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  const previousDate = globalThis.Date
  let now = previousDate.parse('2025-01-01T00:00:00Z')
  globalThis.Date = class extends previousDate {
    constructor(...args) { super(...(args.length ? args : [now])) }
    static now() { return now }
  }
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  try {
    await store.initStore()
    const created = store.createConversation()
    await nextTick()
    const conversation = store.conversations.value.find((item) => item.id === created.id)
    await store.persistNow()
    const original = await db.conversations.get(conversation.id)

    now = previousDate.parse('2025-01-01T00:01:00Z')
    conversation.messages.push({ id: 'reply', role: 'assistant', content: 'partial', turnId: 'turn', createdAt: Date.now() })
    await nextTick()
    await store.persistNow()
    const added = await db.conversations.get(conversation.id)
    expect(added.updatedAt ?? original.createdAt, 'message added: last activity advances').toBeGreaterThan(original.updatedAt ?? original.createdAt)

    now = previousDate.parse('2025-01-01T00:02:00Z')
    delete conversation.messages.find((message) => message.id === 'reply').turnId
    await nextTick()
    await store.persistNow()
    const settled = await db.conversations.get(conversation.id)
    expect(settled.updatedAt, 'reply settles: last activity advances').toBeGreaterThan(added.updatedAt)

    now = previousDate.parse('2025-01-01T00:03:00Z')
    conversation.title = 'sentinel-edited-title'
    await nextTick()
    await store.persistNow()
    const renamed = await db.conversations.get(conversation.id)
    expect(renamed.title, 'title edited: title is saved').toBe('sentinel-edited-title')
    expect(renamed.updatedAt, 'title edited: last activity unchanged').toBe(settled.updatedAt)
  } finally {
    db.close()
    globalThis.Date = previousDate
    restoreDatabase()
  }
})
// PER-3
test('hiding or closing the tab flushes edits before the debounce', async () => {
  const restoreDatabase = freshDatabase()
  const previousDocument = globalThis.document
  const previousAddEventListener = globalThis.addEventListener
  const previousSetTimeout = globalThis.setTimeout
  const previousClearTimeout = globalThis.clearTimeout
  const windowEvents = new EventTarget()
  const documentEvents = new EventTarget()
  documentEvents.documentElement = { style: {} }
  documentEvents.visibilityState = 'hidden'
  globalThis.document = documentEvents
  globalThis.addEventListener = windowEvents.addEventListener.bind(windowEvents)
  vi.resetModules()
  globalThis.setTimeout = () => 1
  globalThis.clearTimeout = () => {}
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  try {
    await store.initStore()
    const created = store.createConversation()
    await nextTick()
    const conversation = store.conversations.value.find((item) => item.id === created.id)
    await store.persistNow()
    for (const c of [
      { name: 'tab closes', target: windowEvents, event: 'pagehide' },
      { name: 'tab hides', target: documentEvents, event: 'visibilitychange' },
    ]) {
      const title = `sentinel-${c.name}`
      conversation.title = title
      await nextTick()
      expect((await db.conversations.get(conversation.id)).title, `${c.name}: edit is pending`).not.toBe(title)
      c.target.dispatchEvent(new Event(c.event))
      let stored
      for (let i = 0; i < 50; i++) {
        await setImmediate()
        stored = await db.conversations.get(conversation.id)
        if (stored.title === title) break
      }
      expect(stored.title, `${c.name}: pending edit is saved`).toBe(title)
    }
  } finally {
    db.close()
    globalThis.setTimeout = previousSetTimeout
    globalThis.clearTimeout = previousClearTimeout
    restoreDatabase()
    if (previousDocument === undefined) delete globalThis.document
    else globalThis.document = previousDocument
    if (previousAddEventListener === undefined) delete globalThis.addEventListener
    else globalThis.addEventListener = previousAddEventListener
  }
})
// PER-2
test('a failed multi-record save rolls back and can be retried', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  try {
    await store.initStore()
    const created = store.createConversation()
    await nextTick()
    const conversation = store.conversations.value.find((item) => item.id === created.id)
    await store.persistNow()
    const before = await db.conversations.get(conversation.id)

    conversation.title = 'sentinel-retried-title'
    const createdDoc = store.createDoc({ name: 'sentinel-document', text: () => {}, source: 'test' })
    await nextTick()
    const doc = store.docs.value.find((item) => item.id === createdDoc.id)
    expect(await store.persistNow(), 'failure: save reports failure').toBe(false)
    expect((await db.conversations.get(conversation.id)).title, 'failure: conversation update rolls back').toBe(before.title)
    expect(await db.docs.get(doc.id), 'failure: document is not saved').toBeUndefined()

    doc.text = 'sentinel-saved-document'
    await nextTick()
    expect(await store.persistNow(), 'retry: save succeeds').toBe(true)
    expect((await db.conversations.get(conversation.id)).title, 'retry: conversation update is saved').toBe('sentinel-retried-title')
    expect((await db.docs.get(doc.id))?.text, 'retry: document is saved').toBe('sentinel-saved-document')
  } finally {
    db.close()
    restoreDatabase()
  }
})
// PER-4
test('stale tabs keep separate conversation edits and add usage', async () => {
  const restoreDatabase = freshDatabase()
  const previousDate = globalThis.Date
  const now = previousDate.parse('2025-02-03T12:00:00Z')
  globalThis.Date = class extends previousDate {
    constructor(...args) { super(...(args.length ? args : [now])) }
    static now() { return now }
  }
  vi.resetModules()
  const first = await import('../src/state/store.js')
  const firstUsage = await import('../src/state/usage.js')
  const firstDb = (await import('../src/state/db.js')).db
  let secondDb
  try {
    await first.initStore()
    const firstId = first.createConversation().id
    const secondId = first.createConversation().id
    await nextTick()
    await first.persistNow()

    vi.resetModules()
    const second = await import('../src/state/store.js')
    const secondUsage = await import('../src/state/usage.js')
    secondDb = (await import('../src/state/db.js')).db
    await second.initStore()

    first.conversations.value.find((item) => item.id === firstId).title = 'sentinel-first-tab'
    await nextTick()
    await first.persistNow()
    second.conversations.value.find((item) => item.id === secondId).title = 'sentinel-second-tab'
    await nextTick()
    await second.persistNow()
    expect((await secondDb.conversations.get(firstId)).title, 'different conversations: first tab edit survives stale second tab').toBe('sentinel-first-tab')
    expect((await secondDb.conversations.get(secondId)).title, 'different conversations: second tab edit survives').toBe('sentinel-second-tab')

    firstUsage.recordUsage('chat', { model: 'sentinel-model', calls: 2, input: 3 })
    await first.persistNow()
    secondUsage.recordUsage('chat', { model: 'sentinel-model', calls: 4, input: 5 })
    await second.persistNow()
    const usage = await secondDb.usage.get(['2025-02-03', 'sentinel-model', 'chat'])
    expect(usage?.calls, 'usage in both tabs: call counts add').toBe(6)
    expect(usage?.input, 'usage in both tabs: input tokens add').toBe(8)
  } finally {
    firstDb.close()
    secondDb?.close()
    globalThis.Date = previousDate
    restoreDatabase()
  }
})
// PER-12
test('an upgrade in another tab flushes pending edits before one reload', async () => {
  const restoreDatabase = freshDatabase()
  const previousLocation = globalThis.location
  const previousSetTimeout = globalThis.setTimeout
  const previousClearTimeout = globalThis.clearTimeout
  let reloads = 0
  let conversationId
  let atReload
  globalThis.location = { reload: () => { reloads++; atReload = db.conversations.get(conversationId) } }
  globalThis.setTimeout = () => 1
  globalThis.clearTimeout = () => {}
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  await import('../src/state/reload.js')
  try {
    await store.initStore()
    const created = store.createConversation()
    conversationId = created.id
    await nextTick()
    const conversation = store.conversations.value.find((item) => item.id === created.id)
    await store.persistNow()
    conversation.title = 'sentinel-upgrade-edit'
    await nextTick()
    expect((await db.conversations.get(conversation.id)).title, 'upgrade: edit is pending').not.toBe('sentinel-upgrade-edit')
    const upgrade = indexedDB.open('conversa', db.backendDB().version + 1)
    upgrade.onsuccess = () => upgrade.result.close()
    for (let i = 0; i < 50 && reloads === 0; i++) await setImmediate()
    expect(reloads, 'upgrade: tab reloads once').toBe(1)
    expect((await atReload).title, 'upgrade: pending edit is saved before reload').toBe('sentinel-upgrade-edit')
  } finally {
    db.close()
    globalThis.setTimeout = previousSetTimeout
    globalThis.clearTimeout = previousClearTimeout
    if (previousLocation === undefined) delete globalThis.location
    else globalThis.location = previousLocation
    restoreDatabase()
  }
})
// PER-7
test('document history is bounded and undo restores the last saved revision', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  try {
    await store.initStore()
    const id = store.createDoc({ name: 'history', text: 'revision-0', source: 'test' }).id
    await nextTick()
    const doc = store.docs.value.find((item) => item.id === id)
    let count = 0
    let stopped = false
    let revision = 0
    for (; revision < 128; revision++) {
      store.updateDocText(doc, `revision-${revision + 1}`)
      await nextTick()
      await store.persistNow()
      const length = (await db.docs.get(id)).versions.length
      if (length === count) { stopped = true; break }
      count = length
    }
    expect(stopped && count > 0, 'history stops growing: stored versions reach a bound').toBe(true)
    for (let i = 0; i < 3; i++) {
      revision++
      store.updateDocText(doc, `revision-${revision + 1}`)
      await nextTick()
      await store.persistNow()
      const saved = await db.docs.get(id)
      expect(saved.versions.length, 'history stops growing: additional saves retain the bound').toBe(count)
      expect(saved.versions.at(-1).text, 'newest versions remain: latest saved text is retained').toBe(`revision-${revision}`)
      expect(saved.versions.some((version) => version.text === 'revision-0'), 'oldest version leaves: first revision is removed').toBe(false)
    }
    store.undoDocRevision(doc)
    await nextTick()
    await store.persistNow()
    expect((await db.docs.get(id)).text, 'undo restores the latest saved version').toBe(`revision-${revision}`)
  } finally {
    db.close()
    restoreDatabase()
  }
})
// PER-9
test('templates copy conversation state and workspace deletion detaches conversations', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  try {
    await store.initStore()
    const workspaceId = store.createWorkspace('workspace').id
    const docId = store.createDoc({ name: 'shared', text: 'shared text', source: 'test' }).id
    const sourceId = store.createConversation().id
    await nextTick()
    const source = store.conversations.value.find((item) => item.id === sourceId)
    source.workspaceId = workspaceId
    source.usage = { usd: 7 }
    source.docIds = [docId]
    source.cards.push({ id: 'source-card', content: 'card sentinel', triggers: 'test' })
    source.messages.push({ id: 'source-message', role: 'user', content: 'message sentinel', createdAt: Date.now() })
    const templateId = store.saveAsTemplate(source).id
    await nextTick()
    const template = store.templates.value.find((item) => item.id === templateId)
    const cloneId = store.createFromTemplate(template).id
    await nextTick()
    const clone = store.conversations.value.find((item) => item.id === cloneId)
    await store.persistNow()
    const savedTemplate = await db.conversations.get(templateId)
    const savedClone = await db.conversations.get(cloneId)
    expect(savedTemplate.workspaceId, 'template keeps workspace').toBe(workspaceId)
    expect(savedTemplate.usage?.usd, 'template keeps cost').toBe(7)
    expect(savedClone.workspaceId, 'new conversation joins workspace').toBe(workspaceId)
    expect(savedClone.usage?.usd ?? 0, 'new conversation starts at zero cost').toBe(0)
    expect(savedClone.cards[0].content, 'cards are copied: content retained').toBe('card sentinel')
    expect(savedClone.cards[0].id, 'cards are copied: ids differ').not.toBe(savedTemplate.cards[0].id)
    const templateMessage = (await db.messages.where('convoId').equals(templateId).toArray()).find((item) => item.content === 'message sentinel')
    const cloneMessage = (await db.messages.where('convoId').equals(cloneId).toArray()).find((item) => item.content === 'message sentinel')
    expect(templateMessage?.id, 'messages are copied: template message remains').toBeTruthy()
    expect(cloneMessage?.id, 'messages are copied: ids differ').toBeTruthy()
    expect(cloneMessage?.id, 'messages are copied: ids differ').not.toBe(templateMessage?.id)
    expect(new Set(savedClone.docIds), 'shared documents are attached').toEqual(new Set(savedTemplate.docIds))
    expect(savedClone.docIds, 'shared documents include the original').toContain(docId)
    clone.docIds.push('another-attachment')
    expect(template.docIds, 'attachment lists are independent').not.toContain('another-attachment')
    expect(clone.docIds, 'attachment lists are independent: clone changed').toContain('another-attachment')
    store.deleteWorkspace(workspaceId)
    await nextTick()
    await store.persistNow()
    for (const id of [sourceId, templateId, cloneId]) {
      const saved = await db.conversations.get(id)
      expect(saved, `workspace deletion: ${id} survives`).toBeTruthy()
      expect(saved.workspaceId, `workspace deletion: ${id} detaches`).toBeNull()
    }
    expect(await db.workspaces.get(workspaceId), 'workspace deletion: workspace is removed').toBeUndefined()
  } finally {
    db.close()
    restoreDatabase()
  }
})
async function seedLegacy(entries, unsupported = false) {
  const legacy = new Dexie('keyval-store')
  legacy.version(1).stores(unsupported ? { older: '' } : { keyval: '' })
  await legacy.open()
  const table = legacy.table(unsupported ? 'older' : 'keyval')
  for (const [key, value] of entries) await table.put(value, key)
  legacy.close()
}

// PER-11
test('migration is repeatable and leaves legacy data intact on failure', async () => {
  for (const name of ['fresh install', 'successful migration', 'unsupported layout', 'inconsistent data']) {
    const restoreDatabase = freshDatabase()
    const conversation = { id: 'legacy-id', title: 'legacy title', createdAt: 1, messages: [] }
    if (name === 'successful migration') await seedLegacy([['conversa_convo:first', conversation]])
    if (name === 'unsupported layout') await seedLegacy([['old-record', 'untouched']], true)
    if (name === 'inconsistent data') await seedLegacy([['conversa_convo:first', conversation], ['conversa_convo:second', conversation]])
    vi.resetModules()
    let store = await import('../src/state/store.js')
    let db = (await import('../src/state/db.js')).db
    try {
      if (name === 'inconsistent data') {
        let startupError
        try { await store.initStore() } catch (error) { startupError = error }
        expect(startupError, 'inconsistent data: startup fails').toBeInstanceOf(Error)
        expect(await db.conversations.count(), 'inconsistent data: new tables roll back').toBe(0)
        expect((await indexedDB.databases()).some((item) => item.name === 'keyval-store'), 'inconsistent data: original remains').toBe(true)
      } else {
        await store.initStore()
        if (name === 'fresh install') {
          expect(store.conversations.value.length, 'fresh install: no conversations').toBe(0)
          expect((await indexedDB.databases()).some((item) => item.name === 'keyval-store'), 'fresh install: no legacy database').toBe(false)
        }
        if (name === 'unsupported layout') {
          expect((await indexedDB.databases()).some((item) => item.name === 'keyval-store'), 'unsupported layout: old database remains').toBe(true)
          const legacy = new Dexie('keyval-store')
          legacy.version(1).stores({ older: '' })
          expect(await legacy.table('older').get('old-record'), 'unsupported layout: old record remains').toBe('untouched')
          legacy.close()
        }
        if (name === 'successful migration') {
          expect((await indexedDB.databases()).some((item) => item.name === 'keyval-store'), 'successful migration: old database deleted').toBe(false)
          await seedLegacy([['conversa_convo:later', { ...conversation, id: 'later-id', title: 'later title' }]])
          db.close()
          vi.resetModules()
          store = await import('../src/state/store.js')
          db = (await import('../src/state/db.js')).db
          let startupError
          try { await store.initStore() } catch (error) { startupError = error }
          expect(startupError, 'second start: startup succeeds').toBeUndefined()
          expect(store.conversations.value.some((item) => item.id === 'legacy-id'), 'second start: first migration remains').toBe(true)
          expect(store.conversations.value.some((item) => item.id === 'later-id'), 'second start: new legacy data is not migrated').toBe(false)
          expect((await indexedDB.databases()).some((item) => item.name === 'keyval-store'), 'second start: new legacy database is left alone').toBe(true)
        }
      }
    } finally {
      db.close()
      restoreDatabase()
    }
  }
})
// PER-10
test('legacy records migrate into linked tables with their data and defaults', async () => {
  const restoreDatabase = freshDatabase()
  await seedLegacy([
    ['conversa_convo:legacy', { id: 'legacy-conversation', title: 'legacy title', createdAt: 10, messages: [
      { id: 'legacy-message', role: 'user', content: 'message sentinel', createdAt: 20, imageIds: ['supported-image'] },
      { id: 'legacy-reply', role: 'assistant', content: 'reply sentinel', createdAt: 30 },
    ] }],
    ['conversa_workspaces', [{ id: 'legacy-workspace', systemPrompt: 'prompt sentinel', docs: [{ id: 'inline-doc', name: 'inline', text: 'inline sentinel' }] }]],
    ['conversa_docs', [{ id: 'shared-doc', name: 'shared', text: 'shared sentinel' }]],
    ['conversa_img:supported', { id: 'supported-image', data: 'image-data', media_type: 'image/png' }],
    ['conversa_img:unsupported', { id: 'unsupported-image', data: 'image-data', media_type: 'image/svg+xml' }],
    ['conversa_runs', [
      { id: 'legacy-run', convoId: 'legacy-conversation', input: {}, settings: {}, prepared: { goal: 'goal sentinel' }, events: [{ kind: 'first' }, { kind: 'second' }] },
      { id: 'orphan-run', input: {}, settings: {}, prepared: { goal: 'orphan' }, events: [] },
    ]],
    ['conversa_usage', { '2025-01-01': { 'legacy-model': { chat: { calls: 3, input: 11, usd: 0.5, unpriced: 2 } } } }],
    ['conversa_global', { model: 'saved model sentinel' }],
  ])
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  try {
    await store.initStore()
    const row = await db.conversations.get('legacy-conversation')
    expect(row?.title, 'conversation: metadata migrated').toBe('legacy title')
    expect(new Set(row.messageIds), 'linked messages: ids migrated').toEqual(new Set(['legacy-message', 'legacy-reply']))
    const messages = await db.messages.where('convoId').equals('legacy-conversation').toArray()
    expect(new Set(messages.map((item) => item.content)), 'linked messages: bodies migrated').toEqual(new Set(['message sentinel', 'reply sentinel']))
    expect(row.updatedAt, 'last activity: derived from final message').toBe(30)
    const workspace = await db.workspaces.get('legacy-workspace')
    expect(workspace.messages.some((item) => item.role === 'system' && item.content === 'prompt sentinel'), 'workspace prompt: becomes a message').toBe(true)
    expect(workspace.docIds, 'inline document: workspace references migrated document').toContain('inline-doc')
    expect((await db.docs.get('inline-doc'))?.text, 'inline document: body migrated').toBe('inline sentinel')
    expect((await db.docs.get('shared-doc'))?.text, 'shared document: body migrated').toBe('shared sentinel')
    expect((await db.images.get('supported-image'))?.data, 'images: supported image retained').toBe('image-data')
    expect(await db.images.get('unsupported-image'), 'images: unsupported format dropped').toBeUndefined()
    const run = await db.runs.get('legacy-run')
    expect(run?.convoId, 'run: linked to conversation').toBe('legacy-conversation')
    expect(run.prepared.brief.objective, 'run plan defaults: goal retained').toBe('goal sentinel')
    for (const field of ['scope', 'constraints', 'questions']) expect(Array.isArray(run.prepared.brief[field]), `run plan defaults: ${field} is a list`).toBe(true)
    expect(run.prepared.brief.scope.length, 'run plan defaults: scope supplied').toBeGreaterThan(0)
    expect(run.prepared.brief.constraints.length, 'run plan defaults: constraints supplied').toBeGreaterThan(0)
    expect(await db.runs.get('orphan-run'), 'run without conversation: dropped').toBeUndefined()
    expect((await db.runEvents.where('runId').equals('legacy-run').toArray()).map((item) => item.kind), 'run event order: retained').toEqual(['first', 'second'])
    const usage = await db.usage.get(['2025-01-01', 'legacy-model', 'chat'])
    for (const [field, value] of Object.entries({ calls: 3, input: 11, usd: 0.5, unpriced: 2 })) expect(usage?.[field], `usage: ${field} retained`).toBe(value)
    expect((await db.meta.get('global'))?.value?.model, 'global settings: retained').toBe('saved model sentinel')
  } finally {
    db.close()
    restoreDatabase()
  }
})
// PER-1
test('saved conversations reload with messages, values, images and lazy loading', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  try {
    await store.initStore()
    const olderId = store.createConversation().id
    const newerId = store.createConversation().id
    await nextTick()
    const older = store.conversations.value.find((item) => item.id === olderId)
    const newer = store.conversations.value.find((item) => item.id === newerId)
    older.createdAt = 10
    newer.createdAt = 20
    older.title = 'edited title sentinel'
    await store.createImage({ id: 'immediate-image', data: 'image sentinel', media_type: 'image/png' })
    expect((await db.images.get('immediate-image'))?.data, 'attached image: saved immediately').toBe('image sentinel')
    older.messages.push({
      id: 'saved-message', role: 'assistant', content: 'message sentinel', createdAt: 11, imageIds: ['immediate-image'],
      artifacts: [{ tool: 'sentinel-tool', output: { result: 'tool result sentinel' } }],
      extra: { nested: { value: 'nested sentinel' }, date: new Date('2025-01-02T03:04:05Z'), nan: NaN, zero: 0, empty: '', positive: Infinity, negative: -Infinity },
    })
    older.messages.push({ id: 'stray-a', role: 'user', content: 'later stray', createdAt: 13 })
    older.messages.push({ id: 'stray-z', role: 'user', content: 'earlier stray', createdAt: 12 })
    await nextTick()
    await store.persistNow()
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    expect(store.conversations.value.map((item) => item.id), 'conversation list: newest first').toEqual([newerId, olderId])
    const loaded = store.conversations.value.find((item) => item.id === olderId)
    expect(loaded.title, 'edited title: survives reload').toBe('edited title sentinel')
    expect(loaded.messages, 'unopened conversation: messages are lazy').toBeUndefined()
    await store.ensureLoaded(loaded)
    expect(Array.isArray(loaded.messages), 'unopened conversation: loads on demand').toBe(true)
    const message = loaded.messages.find((item) => item.id === 'saved-message')
    expect(message?.content, 'new message: survives reload').toBe('message sentinel')
    expect(message?.artifacts?.[0]?.output?.result, 'tool result: survives reload').toBe('tool result sentinel')
    expect(message?.extra?.nested?.value, 'nested extra data: survives reload').toBe('nested sentinel')
    expect(message.extra.date instanceof Date, 'date: type survives reload').toBe(true)
    expect(message.extra.date.toISOString(), 'date: value survives reload').toBe('2025-01-02T03:04:05.000Z')
    expect(Number.isNaN(message.extra.nan), 'NaN: survives reload').toBe(true)
    expect(message.extra.zero, 'zero: survives reload').toBe(0)
    expect(message.extra.empty, 'empty string: survives reload').toBe('')
    expect(message.extra.positive, 'positive infinity: survives reload').toBe(Infinity)
    expect(message.extra.negative, 'negative infinity: survives reload').toBe(-Infinity)
    expect(store.imagesOf(message)[0]?.data, 'attached image: loads with its message').toBe('image sentinel')
    const snapshot = await store.exportData()
    const exported = snapshot.conversations.find((item) => item.id === olderId)
    exported.messageIds = exported.messageIds.filter((id) => id !== 'stray-a' && id !== 'stray-z')
    await store.restoreData(snapshot)
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    const withStrays = store.conversations.value.find((item) => item.id === olderId)
    await store.ensureLoaded(withStrays)
    expect(withStrays.messages.slice(-2).map((item) => item.id), 'unlisted messages: ordered by creation time').toEqual(['stray-z', 'stray-a'])
    store.createDoc({ name: 'invalid', text: () => {}, source: 'test' })
    await nextTick()
    expect(await store.persistNow(), 'unstorable value: save reports failure').toBe(false)
    const { notifications } = await import('../src/utils/notify.js')
    expect(notifications.value.some((item) => item.key === 'storage'), 'unstorable value: storage notice is shown').toBe(true)
  } finally {
    db.close()
    restoreDatabase()
  }
})

// PER-5
test('deleting loaded and unopened conversations cascades owned records', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  try {
    await store.initStore()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const oldId = store.createConversation().id
    const deletedId = store.createConversation().id
    const keptId = store.createConversation().id
    await nextTick()
    const old = store.conversations.value.find((c) => c.id === oldId)
    const deleted = store.conversations.value.find((c) => c.id === deletedId)
    const kept = store.conversations.value.find((c) => c.id === keptId)
    old.createdAt = 10
    deleted.createdAt = 20
    kept.createdAt = 30
    for (const [id, data] of [['exclusive-image', 'exclusive'], ['shared-image', 'shared'], ['unopened-image', 'unopened']]) {
      await store.createImage({ id, data, media_type: 'image/png' })
    }
    old.messages.push({ id: 'unopened-message', role: 'user', content: 'old message', imageIds: ['unopened-image'], createdAt: 11 })
    old.messages.push({ id: 'unopened-report-reply', role: 'assistant', content: '', createdAt: 12 })
    const oldRun = store.createRun(old, 'unopened-message', 'unopened-report-reply', {}, { brief: { questions: [] } }, {})
    oldRun.events.push({ kind: 'source', marker: 'unopened event' })
    store.finishRun(oldRun, { status: 'done', phase: 'finished', payload: { name: 'old report', summary: 'old summary', report: { text: 'unopened report sentinel' } } })
    const oldReportId = oldRun.reportDocId
    deleted.messages.push({ id: 'deleted-message', role: 'user', content: 'delete message', imageIds: ['exclusive-image', 'shared-image'], createdAt: 21 })
    deleted.messages.push({ id: 'report-reply', role: 'assistant', content: '', createdAt: 22 })
    kept.messages.push({ id: 'kept-message', role: 'user', content: 'keep message', imageIds: ['shared-image'], createdAt: 31 })
    const run = store.createRun(deleted, 'deleted-message', 'report-reply', {}, { brief: { questions: [] } }, {})
    run.events.push({ kind: 'source', marker: 'run event' })
    store.finishRun(run, { status: 'done', phase: 'finished', payload: { name: 'report', summary: 'summary', report: { text: 'report sentinel' } } })
    const reportId = run.reportDocId
    await nextTick()
    await store.persistNow()
    expect((await db.messages.where('convoId').equals(deletedId).count()), 'loaded setup: messages stored').toBeGreaterThan(0)
    expect(await db.runs.get(run.id), 'loaded setup: run stored').toBeTruthy()
    expect((await db.runEvents.where('runId').equals(run.id).count()), 'loaded setup: run event stored').toBe(1)
    expect((await db.docs.get(reportId))?.text.includes('report sentinel'), 'loaded setup: report stored').toBe(true)
    expect(store.conversations.value.map((c) => c.id).join(','), 'order setup: newest first').toBe([keptId, deletedId, oldId].join(','))

    await store.deleteConversation(deletedId)
    expect(store.conversations.value.map((c) => c.id).join(','), 'loaded deletion: remaining order immediately newest first').toBe([keptId, oldId].join(','))
    await nextTick()
    await store.persistNow()
    expect(await db.conversations.get(deletedId), 'loaded deletion: conversation removed').toBeUndefined()
    expect(await db.messages.where('convoId').equals(deletedId).count(), 'loaded deletion: messages removed').toBe(0)
    expect(await db.runs.get(run.id), 'loaded deletion: run removed').toBeUndefined()
    expect(await db.runEvents.where('runId').equals(run.id).count(), 'loaded deletion: run events removed').toBe(0)
    expect(await db.docs.get(reportId), 'loaded deletion: report removed').toBeUndefined()
    expect(await db.images.get('exclusive-image'), 'loaded deletion: exclusive image removed').toBeUndefined()
    expect((await db.images.get('shared-image'))?.data, 'loaded deletion: other loaded reference retained').toBe('shared')
    expect((await db.messages.get('kept-message'))?.content, 'loaded deletion: other conversation intact').toBe('keep message')

    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    const unopened = store.conversations.value.find((c) => c.id === oldId)
    expect(unopened.messages, 'unopened deletion: conversation is not loaded').toBeUndefined()
    expect((await db.images.get('unopened-image'))?.data, 'unopened deletion: exclusive image stored before deletion').toBe('unopened')
    expect(await db.runs.get(oldRun.id), 'unopened deletion: run stored before deletion').toBeTruthy()
    expect(await db.runEvents.where('runId').equals(oldRun.id).count(), 'unopened deletion: run event stored before deletion').toBe(1)
    expect((await db.docs.get(oldReportId))?.text.includes('unopened report sentinel'), 'unopened deletion: report stored before deletion').toBe(true)
    await store.deleteConversation(oldId)
    await nextTick()
    await store.persistNow()
    expect(await db.conversations.get(oldId), 'unopened deletion: conversation removed').toBeUndefined()
    expect(await db.messages.get('unopened-message'), 'unopened deletion: message removed').toBeUndefined()
    expect(await db.runs.get(oldRun.id), 'unopened deletion: run removed').toBeUndefined()
    expect(await db.runEvents.where('runId').equals(oldRun.id).count(), 'unopened deletion: run events removed').toBe(0)
    expect(await db.docs.get(oldReportId), 'unopened deletion: report removed').toBeUndefined()
    expect(await db.images.get('unopened-image'), 'unopened deletion: exclusive image removed').toBeUndefined()
    expect((await db.images.get('shared-image'))?.data, 'unopened deletion: unrelated shared image retained').toBe('shared')
  } finally {
    db.close()
    vi.useRealTimers()
    restoreDatabase()
  }
})

// PER-6
test('startup collects orphan images and document references govern collection', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  try {
    await store.initStore()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const oldId = store.createConversation().id
    const newId = store.createConversation().id
    await nextTick()
    const old = store.conversations.value.find((c) => c.id === oldId)
    const newer = store.conversations.value.find((c) => c.id === newId)
    old.createdAt = 10
    newer.createdAt = 20
    await store.createImage({ id: 'unopened-reference', data: 'retained image', media_type: 'image/png' })
    await store.createImage({ id: 'orphan-image', data: 'orphan image', media_type: 'image/png' })
    old.messages.push({ id: 'image-owner', role: 'user', content: 'image owner', imageIds: ['unopened-reference'], createdAt: 11 })
    await nextTick()
    await store.persistNow()
    expect((await db.images.get('orphan-image'))?.data, 'startup setup: orphan image stored').toBe('orphan image')
    expect((await db.messages.get('image-owner'))?.imageIds.includes('unopened-reference'), 'startup setup: older message references image').toBe(true)
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    await nextTick()
    await store.persistNow()
    expect(store.conversations.value.find((c) => c.id === oldId).messages, 'startup: image owner remains unopened').toBeUndefined()
    expect(await db.images.get('orphan-image'), 'startup: unused image collected').toBeUndefined()
    expect((await db.images.get('unopened-reference'))?.data, 'startup: image used only by unopened conversation retained').toBe('retained image')

    const conversation = store.conversations.value.find((c) => c.id === newId)
    const other = store.conversations.value.find((c) => c.id === oldId)
    const workspaceId = store.createWorkspace('documents').id
    await nextTick()
    const workspace = store.workspaces.value.find((w) => w.id === workspaceId)
    const workspaceDoc = store.createDoc({ name: 'workspace', text: 'workspace document', source: 'test' }).id
    const sharedDoc = store.createDoc({ name: 'shared', text: 'shared document', source: 'test' }).id
    const localDoc = store.createDoc({ name: 'local', text: 'local document', source: 'test' }).id
    const detachedDoc = store.createDoc({ name: 'detached', text: 'detached document', source: 'test' }).id
    const deletedDoc = store.createDoc({ name: 'deleted', text: 'deleted document', source: 'test' }).id
    workspace.docIds = [workspaceDoc, sharedDoc, deletedDoc]
    conversation.workspaceId = workspaceId
    conversation.docIds = [sharedDoc, localDoc, detachedDoc, deletedDoc]
    other.docIds = [deletedDoc]
    await nextTick()
    await store.persistNow()
    expect((await db.docs.get(detachedDoc))?.text, 'detach setup: document stored').toBe('detached document')
    expect((await db.workspaces.get(workspaceId)).docIds.includes(deletedDoc), 'delete setup: workspace references document').toBe(true)
    expect((await db.conversations.get(other.id)).docIds.includes(deletedDoc), 'delete setup: other conversation references document').toBe(true)

    store.removeDocRef(conversation, detachedDoc)
    store.removeDocRef(conversation, sharedDoc)
    await nextTick()
    await store.persistNow()
    expect(await db.docs.get(detachedDoc), 'last reference: detached document collected').toBeUndefined()
    expect((await db.docs.get(sharedDoc))?.text, 'other reference: workspace document retained').toBe('shared document')
    conversation.docIds.push(sharedDoc)
    await nextTick()
    await store.persistNow()
    store.deleteDoc(deletedDoc)
    await nextTick()
    await store.persistNow()
    expect(await db.docs.get(deletedDoc), 'delete document: record removed').toBeUndefined()
    expect((await db.workspaces.get(workspaceId)).docIds.includes(deletedDoc), 'delete document: workspace detached').toBe(false)
    expect((await db.conversations.get(conversation.id)).docIds.includes(deletedDoc), 'delete document: first conversation detached').toBe(false)
    expect((await db.conversations.get(other.id)).docIds.includes(deletedDoc), 'delete document: second conversation detached').toBe(false)
    const attached = store.attachedDocs(conversation).map((doc) => doc.id)
    expect(attached.indexOf(workspaceDoc), 'documents: workspace document precedes local document').toBeLessThan(attached.indexOf(localDoc))
    expect(attached.includes(workspaceDoc) && attached.includes(localDoc), 'documents: both workspace and local documents included').toBe(true)
    expect(attached.includes(deletedDoc), 'documents: deleted document excluded').toBe(false)
    expect(attached.filter((id) => id === sharedDoc).length, 'documents: shared document listed once').toBe(1)
    await store.importData({ conversations: [{ id: 'stale-attachment', title: 'imported', createdAt: 40, messages: [], docIds: [deletedDoc] }] })
    await nextTick()
    const imported = store.conversations.value.find((c) => c.id === 'stale-attachment')
    expect(imported.docIds.includes(deletedDoc), 'missing document setup: dangling attachment imported').toBe(true)
    expect(store.attachedDocs(imported).some((doc) => doc.id === deletedDoc), 'missing document: omitted from attached documents').toBe(false)
  } finally {
    db.close()
    vi.useRealTimers()
    restoreDatabase()
  }
})
// PER-13
test('an image shared with an unopened conversation or a merge-import twin stays readable after the loaded copy is deleted, and is collected after its final reference', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  try {
    await store.initStore()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const keeperId = store.createConversation().id
    const victimId = store.createConversation().id
    await nextTick()
    const keeper = store.conversations.value.find((c) => c.id === keeperId)
    const victim = store.conversations.value.find((c) => c.id === victimId)
    keeper.createdAt = 10
    victim.createdAt = 20
    await store.createImage({ id: 'shared-image', data: 'shared image', media_type: 'image/png' })
    keeper.messages.push({ id: 'keeper-message', role: 'user', content: 'keeper', imageIds: ['shared-image'], createdAt: 11 })
    victim.messages.push({ id: 'victim-message', role: 'user', content: 'victim', imageIds: ['shared-image'], createdAt: 21 })
    await nextTick()
    await store.persistNow()
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    const keeperUnopened = store.conversations.value.find((c) => c.id === keeperId)
    const victimLoaded = store.conversations.value.find((c) => c.id === victimId)
    expect(keeperUnopened.messages, 'setup: keeper conversation is unopened').toBeUndefined()
    expect(victimLoaded.messages, 'setup: victim conversation is loaded').toBeDefined()

    await store.deleteConversation(victimId)
    await nextTick()
    await store.persistNow()
    expect((await db.images.get('shared-image'))?.data, 'loaded delete: image shared by unopened conversation retained').toBe('shared image')

    await store.importData({
      conversations: [{
        id: 'imported-copy', title: 'imported', createdAt: 30,
        messages: [{ id: 'imported-message', role: 'user', content: 'imported', imageIds: ['shared-image'], createdAt: 31 }],
      }],
      images: [{ id: 'shared-image', data: 'shared image', media_type: 'image/png' }],
    })
    await nextTick()
    await store.persistNow()
    await store.deleteConversation(keeperId)
    await nextTick()
    await store.persistNow()
    expect((await db.images.get('shared-image'))?.data, 'merge-import twin: deleting the last original keeps the copy readable').toBe('shared image')

    await store.deleteConversation('imported-copy')
    await nextTick()
    await store.persistNow()
    expect(await db.images.get('shared-image'), 'final reference: image collected').toBeUndefined()
  } finally {
    db.close()
    vi.useRealTimers()
    restoreDatabase()
  }
})
// PER-14
test('removeMessage keeps an image shared with an unopened conversation and collects it only after the final reference', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  const edit = await import('../src/chat/edit.js')
  try {
    await store.initStore()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const keeperId = store.createConversation().id
    const victimId = store.createConversation().id
    await nextTick()
    const keeper = store.conversations.value.find((c) => c.id === keeperId)
    const victim = store.conversations.value.find((c) => c.id === victimId)
    keeper.createdAt = 10
    victim.createdAt = 20
    await store.createImage({ id: 'per14-shared', data: 'shared', media_type: 'image/png' })
    await store.createImage({ id: 'per14-only', data: 'only', media_type: 'image/png' })
    keeper.messages.push({ id: 'keeper-14', role: 'user', content: 'keeper', imageIds: ['per14-shared'], createdAt: 11 })
    victim.messages.push({ id: 'victim-14', role: 'user', content: 'victim', imageIds: ['per14-shared', 'per14-only'], createdAt: 21 })
    await nextTick()
    await store.persistNow()
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    const edit2 = await import('../src/chat/edit.js')
    await store.initStore()
    const keeperUnopened = store.conversations.value.find((c) => c.id === keeperId)
    const victimLoaded = store.conversations.value.find((c) => c.id === victimId)
    expect(keeperUnopened.messages, 'setup: keeper conversation is unopened').toBeUndefined()
    expect(victimLoaded.messages, 'setup: victim conversation is loaded').toBeDefined()

    await edit2.removeMessage(victimLoaded, 'victim-14', { cancelTurn: async () => {}, releaseImages: store.releaseImages })
    await nextTick()
    await store.persistNow()
    expect((await db.images.get('per14-shared'))?.data, 'message delete: image shared by unopened conversation retained').toBe('shared')
    expect(await db.images.get('per14-only'), 'message delete: exclusive image collected').toBeUndefined()

    await store.deleteConversation(keeperId)
    await nextTick()
    await store.persistNow()
    expect(await db.images.get('per14-shared'), 'final reference: shared image collected').toBeUndefined()
  } finally {
    db.close()
    vi.useRealTimers()
    restoreDatabase()
  }
})
