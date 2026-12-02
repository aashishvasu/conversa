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

// EXP-2
test('backup reports storage failures and the warning downloads the last saved archive', async () => {
  const restoreDatabase = freshDatabase()
  const previousDocument = globalThis.document
  const previousCreateObjectURL = URL.createObjectURL
  const previousRevokeObjectURL = URL.revokeObjectURL
  const previousOpen = indexedDB.open
  const downloads = []
  globalThis.document = {
    documentElement: { style: {}, classList: { toggle() {} } },
    body: { appendChild() {} },
    addEventListener() {},
    createElement() { return { click() {}, remove() {} } },
  }
  URL.createObjectURL = (blob) => { downloads.push(blob); return 'blob:backup' }
  URL.revokeObjectURL = () => {}
  vi.resetModules()
  const store = await import('../src/state/store.js')
  const { db } = await import('../src/state/db.js')
  const { dismiss, notifications } = await import('../src/utils/notify.js')
  const usage = await import('../src/state/usage.js')
  try {
    await store.initStore()
    const firstId = store.createConversation().id
    const secondId = store.createConversation().id
    await nextTick()
    const first = store.conversations.value.find((item) => item.id === firstId)
    first.title = 'last saved title'
    const workspaceId = store.createWorkspace('backup workspace').id
    const docId = store.createDoc({ name: 'backup document', text: 'saved document', source: 'test' }).id
    first.workspaceId = workspaceId
    first.docIds = [docId]
    await store.createImage({ id: 'backup-image', data: 'saved image', media_type: 'image/png' })
    first.messages.push({ id: 'backup-message', role: 'user', content: 'saved message', createdAt: Date.now(), imageIds: ['backup-image'] })
    const run = store.createRun(first, 'prompt', 'backup-message', {}, { brief: {} }, {})
    store.setGlobalSettings({ model: 'backup settings' })
    store.persistGlobal()
    const day = new Date().toISOString().slice(0, 10)
    usage.recordUsage('chat', { model: 'backup-usage', input: 4 })
    await nextTick()
    await store.persistNow()
    first.title = 'unsaved title'
    store.createDoc({ name: 'invalid', text: () => {}, source: 'test' })
    await nextTick()
    await store.downloadExport()
    expect(downloads.length, 'unsavable edit: current backup is refused').toBe(0)
    const failedExport = notifications.value.find((item) => item.key === 'export-failed')
    expect(typeof failedExport?.detail, 'unsavable edit: export failure is explained').toBe('string')
    expect(failedExport.detail.length, 'unsavable edit: explanation is nonempty').toBeGreaterThan(0)
    const storage = notifications.value.find((item) => item.key === 'storage')
    expect(typeof storage?.action?.fn, 'warning action: backup is offered').toBe('function')
    await storage.action.fn()
    expect(downloads.length, 'last saved backup: file downloaded').toBe(1)
    const backup = JSON.parse(await downloads[0].text())
    expect(new Set(backup.conversations.map((item) => item.id)), 'warning action: all conversations downloaded').toEqual(new Set([firstId, secondId]))
    expect(backup.workspaces.some((item) => item.id === workspaceId), 'warning action: workspace downloaded').toBe(true)
    expect(backup.docs.find((item) => item.id === docId)?.text, 'warning action: document downloaded').toBe('saved document')
    expect(backup.images.find((item) => item.id === 'backup-image')?.data, 'warning action: image downloaded').toBe('saved image')
    expect(backup.runs.some((item) => item.id === run.id), 'warning action: run downloaded').toBe(true)
    expect(backup.usage[day]?.['backup-usage']?.chat?.input, 'warning action: usage downloaded').toBe(4)
    expect(backup.settings?.model, 'warning action: settings downloaded').toBe('backup settings')
    expect(backup.conversations.find((item) => item.id === firstId)?.title, 'last saved backup: unsaved edit excluded').toBe('last saved title')
    expect(backup.docs.some((item) => item.name === 'invalid'), 'last saved backup: unsaved document excluded').toBe(false)
    dismiss('export-failed')
    db.backendDB().close()
    indexedDB.open = () => { throw new DOMException('read failed', 'UnknownError') }
    let readError
    try { await store.downloadLastSavedCopy() } catch (error) { readError = error }
    expect(readError, 'read failure: download does not crash').toBeUndefined()
    expect(notifications.value.some((item) => item.key === 'export-failed'), 'read failure: export failure reported').toBe(true)
  } finally {
    indexedDB.open = previousOpen
    db.close()
    URL.createObjectURL = previousCreateObjectURL
    URL.revokeObjectURL = previousRevokeObjectURL
    if (previousDocument === undefined) delete globalThis.document
    else globalThis.document = previousDocument
    restoreDatabase()
  }
})

// EXP-1
test('exports restore and merge browser-owned data without losing links', async () => {
  let restoreDatabase = freshDatabase()
  const previousStorage = globalThis.localStorage
  const storage = new Map([['conversa_token', 'sentinel-secret-token']])
  globalThis.localStorage = {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  }
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  let usage = await import('../src/state/usage.js')
  const { SNAPSHOT_VERSION } = await import('../src/state/snapshot.js')
  try {
    await store.initStore()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const oldId = store.createConversation().id
    const otherId = store.createConversation().id
    await nextTick()
    const old = store.conversations.value.find((c) => c.id === oldId)
    const other = store.conversations.value.find((c) => c.id === otherId)
    old.createdAt = 10
    other.createdAt = 20
    old.title = 'original conversation'
    other.title = 'other conversation'
    const workspaceId = store.createWorkspace('local workspace').id
    const documentId = store.createDoc({ name: 'local document', text: 'original version', source: 'test' }).id
    const unusedDocId = store.createDoc({ name: 'other document', text: 'other text', source: 'test' }).id
    await nextTick()
    const document = store.docs.value.find((d) => d.id === documentId)
    store.updateDocText(document, 'current document')
    old.workspaceId = workspaceId
    old.docIds = [documentId]
    other.docIds = [unusedDocId]
    await store.createImage({ id: 'local-image', data: 'local image bytes', media_type: 'image/png' })
    await store.createImage({ id: 'other-image', data: 'other image bytes', media_type: 'image/png' })
    old.messages.push({ id: 'export-message', role: 'assistant', content: 'unopened reply sentinel', imageIds: ['local-image'], createdAt: 11, turnId: 'pending-turn', generation: { status: 'failed', error: { message: 'sentinel-failure-state' } }, artifacts: [{ tool: 'sentinel-tool', output: { value: 'sentinel-tool-result' } }] })
    other.messages.push({ id: 'other-message', role: 'user', content: 'other message', imageIds: ['other-image'], createdAt: 21 })
    const run = store.createRun(old, 'prompt', 'export-message', {}, { brief: { questions: [] } }, {})
    run.phase = 'local-phase'
    run.events.push({ kind: 'source', marker: 'run event sentinel' })
    store.setGlobalSettings({ model: 'saved-model', temperature: 0.25 })
    store.persistGlobal()
    store.cacheModels([{ id: 'sentinel-model-cache' }])
    const day = new Date().toISOString().slice(0, 10)
    usage.recordUsage('chat', { model: 'export-usage', input: 7, usd: 0.5 })
    await nextTick()
    await store.persistNow()
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    expect(store.conversations.value.find((c) => c.id === oldId).messages, 'full export: source conversation is unopened').toBeUndefined()
    const snapshot = await store.exportData()
    expect(snapshot.version, 'full export: current version').toBe(SNAPSHOT_VERSION)
    expect(Number.isFinite(Date.parse(snapshot.exportedAt)), 'full export: valid export date').toBe(true)
    const text = JSON.stringify(snapshot)
    expect(text.includes('sentinel-secret-token'), 'full export: token excluded').toBe(false)
    expect(text.includes('sentinel-model-cache'), 'full export: model cache excluded').toBe(false)
    const exported = snapshot.conversations.find((c) => c.id === oldId)
    const exportedMessage = exported.messages.find((m) => m.id === 'export-message')
    expect(exportedMessage?.content, 'full export: unopened message included').toBe('unopened reply sentinel')
    expect(exportedMessage?.turnId, 'full export: pending turn excluded').toBeUndefined()
    expect(exportedMessage?.generation, 'full export: failure state excluded').toBeUndefined()
    const single = await store.exportData(oldId)
    expect(single.conversations.length, 'single export: only one conversation').toBe(1)
    expect(single.docs.some((d) => d.id === documentId), 'single export: used document included').toBe(true)
    expect(single.docs.some((d) => d.id === unusedDocId), 'single export: unused document excluded').toBe(false)
    expect(single.images.some((image) => image.id === 'local-image'), 'single export: used image included').toBe(true)
    expect(single.images.some((image) => image.id === 'other-image'), 'single export: unused image excluded').toBe(false)
    expect(store.snapshotInfo(single), 'single export: not a full backup').toBeNull()
    let singleError
    try { await store.restoreData(single) } catch (error) { singleError = error }
    expect(singleError instanceof Error, 'single export: restore refused').toBe(true)
    expect((await db.conversations.get(oldId))?.title, 'single export refusal: existing conversation retained').toBe('original conversation')

    snapshot.prefs.fontScale = 1.25
    snapshot.workspaces.find((w) => w.id === workspaceId).workspaceId = 'illegal-workspace'
    snapshot.workspaces.find((w) => w.id === workspaceId).cardOverrides = { bad: 'skip' }
    db.close()
    restoreDatabase()
    restoreDatabase = freshDatabase()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    usage = await import('../src/state/usage.js')
    await store.initStore()
    expect(await db.conversations.count(), 'round trip: target browser starts empty').toBe(0)
    const prefs = await store.restoreData(snapshot)
    expect(prefs.fontScale, 'restore: display preferences returned').toBe(1.25)
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    usage = await import('../src/state/usage.js')
    await store.initStore()
    const restored = store.conversations.value.find((c) => c.id === oldId)
    expect(restored?.title, 'round trip: unopened conversation restored').toBe('original conversation')
    await store.ensureLoaded(restored)
    const message = restored.messages.find((m) => m.id === 'export-message')
    expect(message?.artifacts?.[0]?.output?.value, 'round trip: tool result restored').toBe('sentinel-tool-result')
    expect(store.imagesOf(message)[0]?.data, 'round trip: image restored').toBe('local image bytes')
    const restoredDoc = await db.docs.get(documentId)
    expect(restoredDoc?.text, 'round trip: document text restored').toBe('current document')
    expect(restoredDoc?.versions.some((version) => version.text === 'original version'), 'round trip: document history restored').toBe(true)
    expect((await db.runs.get(run.id))?.phase, 'round trip: run restored').toBe('local-phase')
    expect((await db.runEvents.where('runId').equals(run.id).toArray())[0]?.marker, 'round trip: run event restored').toBe('run event sentinel')
    expect((await db.usage.get([day, 'export-usage', 'chat']))?.input, 'round trip: usage restored').toBe(7)
    expect((await db.meta.get('global'))?.value?.model, 'round trip: settings restored').toBe('saved-model')
    const restoredWorkspace = await db.workspaces.get(workspaceId)
    expect(Object.hasOwn(restoredWorkspace, 'workspaceId'), 'restore: workspace excludes conversation workspace id').toBe(false)
    expect(Object.hasOwn(restoredWorkspace, 'cardOverrides'), 'restore: workspace excludes conversation overrides').toBe(false)

    restored.messages.push({ id: 'after-backup-message', role: 'user', content: 'after backup', createdAt: 99 })
    const addedId = store.createConversation().id
    const addedWorkspace = store.createWorkspace('after-backup workspace').id
    store.setGlobalSettings({ model: 'server-model' })
    store.globalSettings.value = { ...store.globalSettings.value, model: 'changed-setting' }
    store.persistGlobal()
    usage.recordUsage('chat', { model: 'after-backup-usage', input: 4 })
    await nextTick()
    await store.persistNow()
    expect((await db.messages.get('after-backup-message'))?.content, 'restore replacement setup: later child stored').toBe('after backup')
    expect((await db.meta.get('global'))?.value?.model, 'restore replacement setup: later settings stored').toBe('changed-setting')
    expect((await db.usage.get([day, 'after-backup-usage', 'chat']))?.input, 'restore replacement setup: later usage stored').toBe(4)
    expect(await db.workspaces.get(addedWorkspace), 'restore replacement setup: later workspace stored').toBeTruthy()
    await store.restoreData(snapshot)
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    const replaced = store.conversations.value.find((c) => c.id === oldId)
    await store.ensureLoaded(replaced)
    expect(await db.conversations.get(addedId), 'restore replacement: later conversation removed').toBeUndefined()
    expect(await db.workspaces.get(addedWorkspace), 'restore replacement: later workspace removed').toBeUndefined()
    expect(replaced.messages.some((m) => m.id === 'after-backup-message'), 'restore replacement: later child message removed').toBe(false)
    expect((await db.meta.get('global'))?.value?.model, 'restore replacement: saved settings restored').toBe('saved-model')
    expect(await db.usage.get([day, 'after-backup-usage', 'chat']), 'restore replacement: later usage removed').toBeUndefined()
    expect((await db.usage.get([day, 'export-usage', 'chat']))?.input, 'restore replacement: backup usage retained').toBe(7)

    const newRun = { id: 'imported-run', convoId: 'imported-conversation', serverId: 'imported-run', status: 'running', phase: 'initial-import', events: [], createdAt: 30 }
    const incoming = {
      conversations: [structuredClone(snapshot.conversations.find((c) => c.id === oldId)), { id: 'imported-conversation', title: 'imported', messages: [{ id: 'imported-message', role: 'user', content: 'imported message', imageIds: ['imported-image'], createdAt: 30 }], workspaceId: 'imported-workspace', docIds: ['imported-document'] }],
      docs: [{ ...snapshot.docs.find((d) => d.id === documentId), text: 'incoming overwrite' }, { id: 'imported-document', name: 'imported', text: 'imported document', versions: [] }],
      workspaces: [{ ...snapshot.workspaces.find((w) => w.id === workspaceId), name: 'incoming overwrite' }, { id: 'imported-workspace', name: 'imported workspace', messages: [], cards: [], docIds: ['imported-document'] }],
      images: [{ id: 'local-image', data: 'incoming overwrite', media_type: 'image/png' }, { id: 'imported-image', data: 'imported image', media_type: 'image/png' }],
      runs: [{ ...snapshot.runs.find((r) => r.id === run.id), phase: 'incoming overwrite' }, newRun, structuredClone(newRun)],
    }
    await store.importData(incoming)
    await nextTick()
    const duplicate = store.conversations.value.find((c) => c.id !== oldId && c.title === 'original conversation')
    expect(duplicate?.id, 'merge existing conversation: second copy created').toBeTruthy()
    expect(duplicate?.id, 'merge existing conversation: conversation id changed').not.toBe(oldId)
    const duplicateMessage = duplicate.messages.find((m) => m.content === 'unopened reply sentinel')
    expect(duplicateMessage?.id, 'merge existing conversation: copied message present').toBeTruthy()
    expect(duplicateMessage?.id, 'merge existing conversation: message id changed').not.toBe('export-message')
    expect((await db.images.get('local-image'))?.data, 'merge existing image: local data wins').toBe('local image bytes')
    expect(store.docs.value.find((d) => d.id === documentId)?.text, 'merge existing document: local data wins').toBe('current document')
    expect(store.workspaces.value.find((w) => w.id === workspaceId)?.name, 'merge existing workspace: local data wins').toBe('local workspace')
    expect(store.runById(run.id)?.phase, 'merge existing run: local data wins').toBe('local-phase')
    const imported = store.conversations.value.find((c) => c.id === 'imported-conversation')
    expect(imported?.workspaceId, 'merge new records: conversation linked to workspace').toBe('imported-workspace')
    expect(imported?.docIds.includes('imported-document'), 'merge new records: conversation linked to document').toBe(true)
    expect(imported?.messages[0]?.imageIds.includes('imported-image'), 'merge new records: message linked to image').toBe(true)
    expect(store.workspaces.value.find((w) => w.id === 'imported-workspace')?.docIds.includes('imported-document'), 'merge new records: workspace linked to document').toBe(true)
    expect(store.runById('imported-run')?.convoId, 'merge new records: run linked to conversation').toBe('imported-conversation')
    expect(imported?.createdAt ?? 0, 'merge missing creation time: backfilled').toBeGreaterThan(0)
    store.runById('imported-run').phase = 'edited-after-import'
    await nextTick()
    await store.persistNow()
    expect((await db.runs.get('imported-run'))?.phase, 'merge duplicate run: runById edit persists').toBe('edited-after-import')
    expect((await db.docs.get('imported-document'))?.text, 'merge new document: saved').toBe('imported document')
    expect((await db.images.get('imported-image'))?.data, 'merge new image: saved').toBe('imported image')
    expect((await db.conversations.get('imported-conversation'))?.createdAt, 'merge missing creation time: saved').toBeGreaterThan(0)

    const missing = structuredClone(snapshot)
    delete missing.settings
    const invalidKey = structuredClone(snapshot)
    invalidKey.docs.push({ id: {}, name: 'invalid key', text: 'invalid', versions: [] })
    expect(store.snapshotInfo(invalidKey), 'failure part-way setup: snapshot passes shape validation').toBeTruthy()
    for (const [name, data] of [
      ['older version', { ...snapshot, version: SNAPSHOT_VERSION - 1 }],
      ['newer version', { ...snapshot, version: SNAPSHOT_VERSION + 1 }],
      ['wrong shape', { ...snapshot, conversations: 'not a list' }],
      ['missing settings', missing],
      ['failure part-way', invalidKey],
    ]) {
      if (name !== 'failure part-way') expect(store.snapshotInfo(data), `${name}: validation rejects`).toBeNull()
      let error
      try { await store.restoreData(data) } catch (caught) { error = caught }
      expect(error instanceof Error, `${name}: restore refused`).toBe(true)
      expect((await db.runs.get('imported-run'))?.phase, `${name}: existing run untouched`).toBe('edited-after-import')
      expect((await db.messages.get('imported-message'))?.content, `${name}: existing child message untouched`).toBe('imported message')
      expect((await db.docs.get('imported-document'))?.text, `${name}: existing document untouched`).toBe('imported document')
      expect((await db.conversations.get('imported-conversation'))?.title, `${name}: existing conversation untouched`).toBe('imported')
      expect((await db.workspaces.get('imported-workspace'))?.name, `${name}: existing workspace untouched`).toBe('imported workspace')
      expect((await db.images.get('imported-image'))?.data, `${name}: existing image untouched`).toBe('imported image')
      expect((await db.meta.get('global'))?.value?.model, `${name}: settings untouched`).toBe('saved-model')
      expect((await db.usage.get([day, 'export-usage', 'chat']))?.input, `${name}: usage untouched`).toBe(7)
    }
  } finally {
    db.close()
    vi.useRealTimers()
    if (previousStorage === undefined) delete globalThis.localStorage
    else globalThis.localStorage = previousStorage
    restoreDatabase()
  }
})

// EXP-3
test('export message order agrees with a lazy-loaded conversation, including skipped ids and strays', async () => {
  const restoreDatabase = freshDatabase()
  vi.resetModules()
  let store = await import('../src/state/store.js')
  let db = (await import('../src/state/db.js')).db
  try {
    await store.initStore()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const id = store.createConversation().id
    await nextTick()
    const convo = store.conversations.value.find((c) => c.id === id)
    convo.createdAt = 10
    convo.title = 'ordering conversation'
    convo.messages.push({ id: 'first', role: 'user', content: 'first', createdAt: 1 })
    convo.messages.push({ id: 'second', role: 'assistant', content: 'second', createdAt: 2 })
    convo.messages.push({ id: 'third', role: 'user', content: 'third', createdAt: 3 })
    convo.messages.push({ id: 'stray-null', role: 'user', content: 'no date', createdAt: undefined })
    convo.messages.push({ id: 'stray-a', role: 'user', content: 'stray a', createdAt: 7 })
    convo.messages.push({ id: 'stray-b', role: 'user', content: 'stray b', createdAt: 5 })
    convo.messages.push({ id: 'stray-b2', role: 'user', content: 'stray b2', createdAt: 5 })
    await nextTick()
    await store.persistNow()
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    // The stored record cites only first+third; second and the strays are unlisted. Rewrite before the reload so the fresh boot reads it.
    const stored = await db.conversations.get(id)
    stored.messageIds = ['first', 'missing-id', 'third']
    await db.conversations.put(stored)
    db.close()
    vi.resetModules()
    store = await import('../src/state/store.js')
    db = (await import('../src/state/db.js')).db
    await store.initStore()
    const loaded = store.conversations.value.find((c) => c.id === id)
    await store.ensureLoaded(loaded)
    const loadedOrder = loaded.messages.map((m) => m.id)
    expect(loadedOrder.slice(0, 2), 'lazy load: messageIds drive order and a missing id is skipped').toEqual(['first', 'third'])
    expect(loadedOrder.slice(2, 3), 'lazy load: a stray with no createdAt sorts first').toEqual(['stray-null'])
    expect(loadedOrder.slice(3, 4), 'lazy load: dated strays follow').toEqual(['second'])
    expect(loadedOrder.slice(4, 6), 'lazy load: equal createdAt keeps stored order').toEqual(['stray-b', 'stray-b2'])
    const snapshot = await store.exportData()
    const exportedOrder = snapshot.conversations.find((c) => c.id === id).messages.map((m) => m.id)
    expect(exportedOrder, 'export: same ordering as a lazy-loaded conversation').toEqual(loadedOrder)
  } finally {
    db.close()
    vi.useRealTimers()
    restoreDatabase()
  }
})
// EXP-4
test('groupRunEvents keeps arrival order, strips database keys and gives a run without events an empty list', async () => {
  const { groupRunEvents } = await import('../src/state/persistence.js')
  const runs = [{ id: 'a' }, { id: 'b' }, { id: 'c' }]
  const events = [
    { key: 1, runId: 'a', seq: 1, kind: 'source' },
    { key: 2, runId: 'a', seq: 2, kind: 'wave' },
    { key: 3, runId: 'b', seq: 1, kind: 'done' },
  ]
  const grouped = groupRunEvents(runs, events)
  expect(grouped[0].events.map((e) => e.kind), 'arrival order preserved').toEqual(['source', 'wave'])
  expect(Object.hasOwn(grouped[0].events[0], 'key'), 'database key stripped').toBe(false)
  expect(Object.hasOwn(grouped[0].events[0], 'runId'), 'runId stripped').toBe(false)
  expect(grouped[1].events.map((e) => e.kind), 'second run events grouped by runId').toEqual(['done'])
  expect(grouped[2].events, 'run without events gets an empty list').toEqual([])
})
