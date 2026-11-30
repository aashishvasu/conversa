import { test, expect } from 'vitest'
import { buildPayload } from '../src/prompt/payload.js'
import { chatRequest } from '../src/prompt/request.js'
import { buildResearchInput } from '../src/prompt/research-input.js'
import { effectiveCards, matchCards } from '../src/prompt/cards.js'
import { ARTIFACT_INSTRUCTION } from '../src/prompt/artifacts.js'
import { enabledTools } from '../src/state/settings.js'
import { addCard, removeCard, reorderCard, setCardOverride } from '../src/prompt/cardMutations.js'

function baseSettings(overrides = {}) {
  return {
    send_system_prompt: true,
    use_recall: true,
    use_memory: true,
    use_cache: false,
    structure_system_prompt: false,
    num_messages_to_send: 2,
    tool_max_rounds: 1,
    tool_max_calls: 1,
    model: 'm',
    temperature: 0,
    max_tokens: 100,
    effort: '',
    tools_enabled: false,
    ...overrides,
  }
}

// REQ-1: system content is ordered workspace prompts as written, conversation system messages,
// documents in full under their names, evidence policy, cards, recall, memory; each of
// send_system_prompt, use_recall, use_memory off removes its part; with send_system_prompt off,
// workspace documents and cards remain.
test('system content is ordered and each switch removes its part', () => {
  const convo = {
    messages: [
      { id: 's', role: 'system', content: 'sentinel-convo-prompt' },
      { id: 'u1', role: 'user', content: 'sentinel-recall-source' },
      { id: 'a1', role: 'assistant', content: 'ok' },
      { id: 'u2', role: 'user', content: 'sentinel-card-trigger ask about sentinel-recall-source please' },
      { id: 'a2', role: 'assistant', content: 'sentinel-reply', artifacts: [{ tool: 'fetch', output: { text: 'ev' } }] },
    ],
    memoryCount: 1,
    memory: 'sentinel-memory',
    cards: [{ id: 'c1', triggers: 'sentinel-card-trigger', content: 'sentinel-card' }],
  }
  const workspace = { messages: [{ role: 'system', content: 'sentinel-ws-prompt' }], cards: [] }
  const docs = [{ name: 'doc-sentinel-name', text: 'sentinel-doc-text' }]

  // all parts on, in order
  const all = buildPayload(convo, baseSettings(), workspace, docs).system
  const sequence = ['sentinel-ws-prompt', 'sentinel-convo-prompt', 'doc-sentinel-name', ARTIFACT_INSTRUCTION, 'sentinel-card', 'sentinel-recall-source', 'sentinel-memory']
  let at = -1
  for (const part of sequence) {
    const i = all.indexOf(part)
    expect(i, `all on: ${part} in order`).toBeGreaterThan(at)
    at = i
  }
  expect(all.includes('doc-sentinel-name'), 'all on: document name present').toBe(true)
  expect(all.indexOf('sentinel-doc-text'), 'all on: document text under its name').toBeGreaterThan(all.indexOf('doc-sentinel-name'))

  // send_system_prompt off removes workspace and conversation system prompts but keeps documents and cards
  const noPrompt = buildPayload(convo, baseSettings({ send_system_prompt: false }), workspace, docs).system
  expect(noPrompt.includes('sentinel-ws-prompt'), 'send_system_prompt off: workspace prompt absent').toBe(false)
  expect(noPrompt.includes('sentinel-convo-prompt'), 'send_system_prompt off: conversation system messages absent').toBe(false)
  expect(noPrompt.includes('doc-sentinel-name'), 'send_system_prompt off: documents remain').toBe(true)
  expect(noPrompt.includes('sentinel-card'), 'send_system_prompt off: cards remain').toBe(true)

  // use_recall off removes the recall part
  const noRecall = buildPayload(convo, baseSettings({ use_recall: false }), workspace, docs).system
  expect(noRecall.includes('sentinel-recall-source'), 'use_recall off: recall absent').toBe(false)
  expect(noRecall.includes('sentinel-memory'), 'use_recall off: memory remains').toBe(true)

  // use_memory off removes the memory part
  const noMemory = buildPayload(convo, baseSettings({ use_memory: false }), workspace, docs).system
  expect(noMemory.includes('sentinel-memory'), 'use_memory off: memory absent').toBe(false)
  expect(noMemory.includes('sentinel-recall-source'), 'use_memory off: recall remains').toBe(true)
})

// REQ-2: a card fires on whole word in any case, on any comma clause, and only when all & terms
// appear; not on a longer word containing the phrase; once for several matches; assistant replies
// are scanned only when enabled; force fires without a match; skip never fires; workspace cards
// come before conversation cards.
test('cards fire on their triggers and obey force', () => {
  const fire = (cards, messages, scanAssistant) => matchCards(cards, messages, scanAssistant)

  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC' }], [{ role: 'user', content: 'the DRAGON flew' }], false), 'whole word, any case').toEqual(['dragon: DC'])
  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC' }], [{ role: 'user', content: 'dragonfly' }], false), 'a longer word containing the phrase does not fire').toEqual([])
  expect(fire([{ id: 'w', triggers: 'dragon, wyrm', content: 'DC' }], [{ role: 'user', content: 'a wyrm came' }], false), 'any comma clause').toEqual(['wyrm: DC'])
  expect(fire([{ id: 'w', triggers: 'dragon & red', content: 'DC' }], [{ role: 'user', content: 'a red dragon' }], false), 'all & terms required: both present fires').toEqual(['dragon & red: DC'])
  expect(fire([{ id: 'w', triggers: 'dragon & red', content: 'DC' }], [{ role: 'user', content: 'a blue dragon' }], false), 'all & terms required: one missing does not fire').toEqual([])
  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC' }], [{ role: 'user', content: 'dragon dragon dragon' }], false), 'fires once for several matches').toEqual(['dragon: DC'])
  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC' }], [{ role: 'user', content: 'plain' }, { role: 'assistant', content: 'dragon' }], false), 'assistant replies not scanned when disabled').toEqual([])
  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC' }], [{ role: 'user', content: 'plain' }, { role: 'assistant', content: 'dragon' }], true), 'assistant replies scanned when enabled').toEqual(['dragon: DC'])
  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC', force: 'include' }], [{ role: 'user', content: 'no match' }], false), 'force fires without a match').toEqual(['DC'])
  expect(fire([{ id: 'w', triggers: 'dragon', content: 'DC', force: 'skip' }], [{ role: 'user', content: 'dragon' }], false), 'skip never fires').toEqual([])

  // workspace cards come before conversation cards
  const ws = { cards: [{ id: 'wc', triggers: 'alpha', content: 'WS' }] }
  const owner = { cards: [{ id: 'cc', triggers: 'beta', content: 'CS' }], cardOverrides: {} }
  const combined = matchCards(effectiveCards(owner, ws), [{ role: 'user', content: 'alpha beta' }], false)
  expect(combined.length, 'workspace before conversation: both present').toBe(2)
  expect(combined.indexOf('alpha: WS'), 'workspace before conversation: workspace card first').toBeLessThan(combined.indexOf('beta: CS'))
})

// REQ-4: add appends a blank card with its own id; a dragged card lands beside its target and
// takes the target's folder; remove leaves the rest in order.
test('add, reorder, and remove edit the card list', () => {
  const owner = { cards: [{ id: 'a', triggers: 'alpha', content: 'one' }] }
  const before = owner.cards.map((c) => c.id)
  addCard(owner)
  const added = owner.cards[owner.cards.length - 1]
  expect(owner.cards.length, 'add appends').toBe(before.length + 1)
  expect(added.triggers, 'added card is blank (triggers)').toBe('')
  expect(added.content, 'added card is blank (content)').toBe('')
  for (const id of before) expect(added.id, `added card id differs from existing ${id}`).not.toBe(id)

  const re = {
    cards: [
      { id: 'p', triggers: 'p', content: 'p', path: 'one' },
      { id: 'q', triggers: 'q', content: 'q', path: 'two' },
      { id: 'r', triggers: 'r', content: 'r', path: 'three' },
    ],
  }
  reorderCard(re, 'r', 'p')
  expect(re.cards.map((c) => c.id).join(','), 'reorder: dragged card lands beside its target').toBe('r,p,q')
  expect(re.cards[0].path, 'reorder: dragged card takes the target folder').toBe('one')
  expect(re.cards.slice(1).map((c) => c.path).join(','), 'reorder: other cards keep their folders').toBe('one,two')

  const rm = {
    cards: [
      { id: 'x', triggers: 'one', content: 'x' },
      { id: 'y', triggers: 'two', content: 'y' },
      { id: 'z', triggers: 'three', content: 'z' },
    ],
  }
  removeCard(rm, 'y')
  expect(rm.cards.map((c) => c.id).join(','), 'remove leaves the rest in order').toBe('x,z')
})

// REQ-7: an image is sent ahead of its message's text on its original turn; an image-only message is sent.
test('images stay on their original turns before text and image-only turns are sent', () => {
  const convo = {
    messages: [
      { id: 'image-only', role: 'user', content: '', imageIds: ['image-only-data'] },
      { id: 'image-with-text', role: 'user', content: 'sentinel-image-message-text', imageIds: ['image-text-data'] },
    ],
  }
  const payload = buildPayload(convo, baseSettings({ num_messages_to_send: 10, use_memory: false, use_recall: false }), null, [], [
    { id: 'image-only-data', media_type: 'image/png', data: 'sentinel-image-only-bytes' },
    { id: 'image-text-data', media_type: 'image/jpeg', data: 'sentinel-image-text-bytes' },
  ])

  expect(payload.messages.length, 'both original image turns are sent').toBe(2)
  expect(payload.messages[0].content[0]?.source?.data, 'image-only turn includes its image').toBe('sentinel-image-only-bytes')
  expect(payload.messages[0].content.some((block) => block.type === 'text'), 'image-only turn has no empty text block').toBe(false)
  expect(payload.messages[1].content[0]?.source?.data, 'image remains on the turn with its text').toBe('sentinel-image-text-bytes')
  expect(payload.messages[1].content[1]?.text, 'image precedes text on the original turn').toBe('sentinel-image-message-text')
})

function cachePromptInput(overrides = {}) {
  const convo = {
    messages: [
      { id: 'system', role: 'system', content: 'sentinel-conversation-prompt' },
      { id: 'old-user', role: 'user', content: 'sentinel-recall-token earlier source' },
      { id: 'old-assistant', role: 'assistant', content: 'older reply' },
      { id: 'current-user', role: 'user', content: 'sentinel-card-trigger sentinel-recall-token' },
      { id: 'current-assistant', role: 'assistant', content: 'sentinel-current-reply', artifacts: [{ tool: 'fetch', output: { text: 'sentinel-evidence-output' } }] },
    ],
    memoryCount: 2,
    memory: 'sentinel-memory-summary',
    cards: [{ id: 'card', triggers: 'sentinel-card-trigger', content: 'sentinel-card-content' }],
  }
  const workspace = { messages: [{ role: 'system', content: 'sentinel-workspace-prompt' }] }
  const docs = [{ name: 'sentinel-document-name', text: 'sentinel-document-text' }]
  const settings = baseSettings({ use_memory: true, use_recall: true, ...overrides })
  return { convo, workspace, docs, settings }
}

// REQ-8: caching puts prompts and documents in the stable block and cards, recall, memory, and evidence policy in the volatile block; without caching system content is one block.
test('system content splits into stable and volatile cache blocks only when caching is on', () => {
  const stableParts = ['sentinel-workspace-prompt', 'sentinel-conversation-prompt', 'sentinel-document-text']
  const volatileParts = ['sentinel-card-content', 'sentinel-recall-token', 'sentinel-memory-summary', ARTIFACT_INSTRUCTION]
  const cases = [
    { name: 'cache on', use_cache: true },
    { name: 'cache off', use_cache: false },
  ]

  for (const c of cases) {
    const { convo, workspace, docs, settings } = cachePromptInput({ use_cache: c.use_cache })
    const system = buildPayload(convo, settings, workspace, docs).system
    if (c.use_cache) {
      expect(Array.isArray(system), `${c.name}: system has stable and volatile blocks`).toBe(true)
      expect(system.length, `${c.name}: system has two blocks`).toBe(2)
      for (const part of stableParts) expect(system[0].includes(part), `${c.name}: stable block includes ${part}`).toBe(true)
      for (const part of volatileParts) expect(system[1].includes(part), `${c.name}: volatile block includes ${part}`).toBe(true)
      for (const part of volatileParts) expect(system[0].includes(part), `${c.name}: stable block excludes ${part}`).toBe(false)
      for (const part of stableParts) expect(system[1].includes(part), `${c.name}: volatile block excludes ${part}`).toBe(false)
    } else {
      expect(typeof system, `${c.name}: system is one block`).toBe('string')
      for (const part of [...stableParts, ...volatileParts]) expect(system.includes(part), `${c.name}: one block includes ${part}`).toBe(true)
    }
  }
})

// REQ-9: with structure_system_prompt, system is an object of named parts in chat mode with caching on and off, and in research preparation.
test('structured system parts stay named across cache modes and research preparation', () => {
  const cases = [
    { name: 'chat cache on', use_cache: true, prepare: false },
    { name: 'chat cache off', use_cache: false, prepare: false },
    { name: 'research preparation', use_cache: true, prepare: true },
  ]

  for (const c of cases) {
    const { convo, workspace, docs, settings } = cachePromptInput({ structure_system_prompt: true, use_cache: c.use_cache })
    const result = c.prepare
      ? buildResearchInput(convo, settings, workspace, docs)
      : chatRequest(convo, settings, workspace, docs)
    const system = result.system
    expect(Boolean(system && typeof system === 'object' && !Array.isArray(system)), `${c.name}: system is an object`).toBe(true)
    expect(Object.hasOwn(system, 'instructions'), `${c.name}: system has named instructions`).toBe(true)
    expect(system.instructions.includes('sentinel-conversation-prompt'), `${c.name}: instructions carry the prompt`).toBe(true)
    expect(Object.hasOwn(system, 'docs'), `${c.name}: system has named documents`).toBe(true)
    expect(system.docs.some((doc) => doc.text === 'sentinel-document-text'), `${c.name}: documents carry their content`).toBe(true)
    expect(Object.hasOwn(system, 'summary'), `${c.name}: system has named memory`).toBe(true)
    expect(system.summary.includes('sentinel-memory-summary'), `${c.name}: memory content is retained`).toBe(true)
    expect(Object.hasOwn(system, 'recall'), `${c.name}: system has named recall`).toBe(true)
    expect(system.recall.includes('sentinel-recall-token'), `${c.name}: recalled message is retained`).toBe(true)
    expect(Object.hasOwn(system, 'cards'), `${c.name}: system has named cards`).toBe(true)
    expect(system.cards.includes('sentinel-card-content'), `${c.name}: card content is retained`).toBe(true)
    expect(Object.hasOwn(system, 'runtime'), `${c.name}: system has named runtime settings`).toBe(true)
    expect(Array.isArray(system.runtime.enabled_tools), `${c.name}: runtime tool list has an array shape`).toBe(true)
    if (c.prepare) {
      expect(Object.hasOwn(system, 'evidence'), `${c.name}: preparation omits the evidence part`).toBe(false)
      expect(result.messages.some((message) => JSON.stringify(message).includes('sentinel-evidence-output')), `${c.name}: preparation omits tool evidence`).toBe(false)
    } else {
      expect(system.evidence, `${c.name}: evidence remains a named part`).toBe(true)
    }
  }
})

// REQ-3
test('conversation card overrides affect only that conversation', () => {
  const workspace = { cards: [
    { id: 'matched', triggers: 'dragon', content: 'sentinel-silenced' },
    { id: 'unmatched', triggers: 'phoenix', content: 'sentinel-forced' },
  ] }
  const original = structuredClone(workspace)
  const first = { mode: 'chat', cards: [] }
  const other = { mode: 'chat', cards: [] }
  const messages = [{ role: 'user', content: 'dragon' }]
  const fired = (convo) => matchCards(effectiveCards(convo, workspace), messages, false).join('\n')

  setCardOverride(first, 'matched', 'skip')
  expect(fired(first).includes('sentinel-silenced'), 'silence: matching card is absent').toBe(false)
  setCardOverride(first, 'unmatched', 'include')
  expect(fired(first).includes('sentinel-forced'), 'force: nonmatching card is present').toBe(true)
  for (let i = 0; i < workspace.cards.length; i++) {
    for (const key of ['id', 'triggers', 'content', 'force']) {
      expect(workspace.cards[i][key], `workspace unchanged: card ${i} ${key}`).toBe(original.cards[i][key])
      expect(Object.hasOwn(workspace.cards[i], key), `workspace unchanged: card ${i} owns ${key}`).toBe(Object.hasOwn(original.cards[i], key))
    }
  }
  expect(fired(other).includes('sentinel-silenced'), 'other conversation: matching card remains active').toBe(true)
  expect(fired(other).includes('sentinel-forced'), 'other conversation: unmatched card remains inactive').toBe(false)
  setCardOverride(first, 'matched', null)
  expect(Object.hasOwn(first.cardOverrides, 'matched'), 'clear: override is removed').toBe(false)
  expect(fired(first).includes('sentinel-silenced'), 'clear: matching card fires again').toBe(true)
  setCardOverride(workspace, 'matched', 'skip')
  expect(Object.hasOwn(workspace, 'cardOverrides'), 'workspace override: no override is stored').toBe(false)
})

// REQ-5
test('send window respects pins, memory coverage, and empty placeholders', () => {
  const limit = 3
  const unpinned = Array.from({ length: 6 }, (_, i) => ({ id: `limit-${i}`, role: 'user', content: `limit-${i}` }))
  const bounded = buildPayload({ messages: unpinned }, baseSettings({ use_memory: false, use_recall: false, num_messages_to_send: limit })).messages
  expect(bounded.length, 'memory off: unpinned turns stay within the configured limit').toBeLessThanOrEqual(limit)
  const turns = [
    { id: 'old-pin', role: 'user', content: 'sentinel-old-pin', pinned: true },
    { id: 'old', role: 'assistant', content: 'sentinel-old' },
    { id: 'middle', role: 'user', content: 'sentinel-middle' },
    { id: 'recent-pin', role: 'assistant', content: 'sentinel-recent-pin', pinned: true },
    { id: 'placeholder', role: 'assistant', content: '' },
    { id: 'latest', role: 'user', content: 'sentinel-latest' },
  ]
  const withoutMemory = buildPayload({ messages: turns }, baseSettings({ use_memory: false, use_recall: false, num_messages_to_send: 3 })).messages
  const contents = withoutMemory.map((message) => message.content)
  expect(contents.filter((text) => text === 'sentinel-old-pin').length, 'outside pin: sent once').toBe(1)
  expect(contents.filter((text) => text === 'sentinel-recent-pin').length, 'inside pin: sent once').toBe(1)
  expect(contents.indexOf('sentinel-old-pin'), 'outside pin: precedes the window').toBeLessThan(contents.indexOf('sentinel-recent-pin'))
  expect(contents.includes('sentinel-middle'), 'memory off: turn outside window omitted').toBe(false)
  expect(contents.length - 1, 'memory off: at most the recent count besides the outside pin').toBeLessThanOrEqual(3)
  expect(contents.some((text) => !text), 'placeholder: empty turn omitted').toBe(false)

  const plain = Array.from({ length: 6 }, (_, i) => ({ id: `coverage-${i}`, role: 'user', content: `coverage-${i}` }))
  const settings = baseSettings({ use_memory: true, use_recall: false, num_messages_to_send: 2 })
  for (const c of [
    { name: 'memory coverage', count: 2, first: 2 },
    { name: 'summary behind', count: 0, first: 0 },
    { name: 'summary ahead', count: 100, first: 4 },
  ]) {
    const result = buildPayload({ messages: plain, memoryCount: c.count }, settings).messages.map((message) => message.content)
    for (let i = c.first; i < plain.length; i++) {
      expect(result.includes(`coverage-${i}`), `${c.name}: turn ${i} coverage`).toBe(true)
    }
  }
})

// REQ-6
test('recall returns related dropped turns with evidence and respects its boundaries', () => {
  const settings = baseSettings({ use_memory: false, use_recall: true, structure_system_prompt: true, num_messages_to_send: 1 })
  const recalled = (messages, overrides = {}) => buildPayload({ messages }, { ...settings, ...overrides }).system.recall ?? ''
  const related = [
    { id: 'first', role: 'user', content: 'quartz sentinel-earlier' },
    { id: 'second', role: 'assistant', content: 'quartz sentinel-later', artifacts: [{ tool: 'fetch', output: { excerpt: 'sentinel-recall-evidence' } }] },
    { id: 'latest', role: 'user', content: 'quartz' },
  ]
  const context = recalled(related)
  expect(context.includes('sentinel-earlier'), 'related: dropped turn returned').toBe(true)
  expect(context.includes('sentinel-later'), 'related: second dropped turn returned').toBe(true)
  expect(context.includes('sentinel-recall-evidence'), 'evidence: recalled reply retains its evidence').toBe(true)
  expect(context.indexOf('sentinel-earlier'), 'order: recalled turns retain original order').toBeLessThan(context.indexOf('sentinel-later'))

  const many = [0, 1, 2, 3].map((i) => ({ id: `old-${i}`, role: 'user', content: `quartz sentinel-choice-${i}` }))
  const limited = recalled([...many, { id: 'new', role: 'user', content: 'quartz' }])
  const positions = many.map((_, i) => limited.indexOf(`sentinel-choice-${i}`)).filter((position) => position >= 0)
  expect(positions.length, 'limit: at least one related turn returned').toBeGreaterThan(0)
  expect(positions.length, 'limit: at most three related turns returned').toBeLessThanOrEqual(3)
  expect(positions.every((position, i) => i === 0 || position > positions[i - 1]), 'limit: selected turns retain original order').toBe(true)

  expect(recalled([{ id: 'old', role: 'user', content: 'giraffe sentinel-unrelated' }, { id: 'new', role: 'user', content: 'quartz' }]).includes('sentinel-unrelated'), 'unrelated: dropped turn omitted').toBe(false)
  expect(recalled([{ id: 'old', role: 'user', content: 'the and you sentinel-common' }, { id: 'new', role: 'user', content: 'the and you' }]), 'common words: no recall').toBe('')
  expect(recalled([{ id: 'pin', role: 'user', content: 'quartz sentinel-already-sent', pinned: true }, { id: 'new', role: 'user', content: 'quartz' }]).includes('sentinel-already-sent'), 'already sent: pinned turn not recalled').toBe(false)
  expect(recalled(related, { use_recall: false }).includes('sentinel-earlier'), 'recall off: related turn omitted').toBe(false)
})

// REQ-11
test('earlier evidence follows replies and is excluded from research preparation', () => {
  const output = { excerpt: 'sentinel-excerpt-only', windowChars: 98765 }
  const artifact = { tool: 'sentinel-evidence-tool', freshUntil: Date.now() - 10000, output }
  const messages = [
    { id: 'reply', role: 'assistant', content: 'sentinel-reply-text', artifacts: [artifact] },
    { id: 'question', role: 'user', content: 'sentinel-follow-up' },
  ]
  const settings = baseSettings({ use_memory: false, use_recall: false, num_messages_to_send: 2 })
  const payload = buildPayload({ messages }, settings)
  const reply = payload.messages.find((message) => message.content.includes('sentinel-reply-text')).content
  const replyEnd = reply.indexOf('sentinel-reply-text') + 'sentinel-reply-text'.length
  const rawOutputAt = reply.indexOf(JSON.stringify(output))
  const evidenceHeader = reply.slice(replyEnd, rawOutputAt)
  expect(reply.indexOf('sentinel-evidence-tool'), 'reply order: evidence follows reply text').toBeGreaterThan(replyEnd)
  expect(rawOutputAt, 'excerpt: raw output follows the reply').toBeGreaterThan(replyEnd)
  expect(evidenceHeader.includes(String(output.windowChars)), 'excerpt: original size is stated outside raw output').toBe(true)
  expect(reply.includes('sentinel-excerpt-only'), 'excerpt: excerpt content is carried').toBe(true)
  expect(/\bstale\b/i.test(evidenceHeader), 'stale: evidence is marked stale').toBe(true)

  const freshMessages = [{ ...messages[0], artifacts: [{ ...artifact, freshUntil: Date.now() + 100000 }] }, messages[1]]
  const freshReply = buildPayload({ messages: freshMessages }, settings).messages[0].content
  expect(/\bstale\b/i.test(freshReply.slice(replyEnd, freshReply.indexOf(JSON.stringify(output)))), 'fresh: evidence is not marked stale').toBe(false)
  expect((payload.system ?? '').includes(ARTIFACT_INSTRUCTION), 'policy with evidence: present').toBe(true)
  const noEvidence = { messages: [{ id: 'reply', role: 'assistant', content: 'sentinel-reply-text' }, messages[1]] }
  expect((buildPayload(noEvidence, settings).system ?? '').includes(ARTIFACT_INSTRUCTION), 'policy without evidence: absent').toBe(false)
  const research = buildResearchInput({ messages }, settings)
  expect((research.system ?? '').includes(ARTIFACT_INSTRUCTION), 'research preparation: policy absent').toBe(false)
  expect(JSON.stringify(research.messages).includes('sentinel-evidence-tool'), 'research preparation: evidence absent').toBe(false)
})

// REQ-12
test('chat requests list only switched-on tools', () => {
  const convo = { messages: [{ id: 'turn', role: 'user', content: 'sentinel-question' }] }
  const switches = { tool_web_search: true, tool_fetch_url: false, tool_datetime: true, tool_calculator: true, tool_random: false }
  const enabled = chatRequest(convo, baseSettings({ ...switches, tools_enabled: true })).enabled_tools
  for (const name of ['search_web', 'datetime', 'calculator']) expect(enabled.includes(name), `one tool off: ${name} remains`).toBe(true)
  for (const name of ['fetch_url', 'random']) expect(enabled.includes(name), `one tool off: ${name} omitted`).toBe(false)
  expect(enabled.length, 'one tool off: no extra tools').toBe(3)
  const off = chatRequest(convo, baseSettings({ ...switches, tools_enabled: false })).enabled_tools
  expect(off.length, 'master off: no tools').toBe(0)
  const missingMaster = { ...switches, num_messages_to_send: 2 }
  expect(chatRequest(convo, missingMaster).enabled_tools.length, 'missing master: no tools despite enabled switches').toBe(0)
  expect(() => enabledTools(), 'missing settings: no error').not.toThrow()
  expect(enabledTools().length, 'missing settings: no tools').toBe(0)
})
