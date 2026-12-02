import { test, expect } from 'vitest'
import { previewCardIds } from '../src/prompt/payload.js'

function settings(overrides = {}) {
  return { use_memory: true, num_messages_to_send: 2, ...overrides }
}

// Five turns; the trigger sits in turn 0, outside a two-turn recent window.
function convoWith(overrides = {}) {
  return {
    messages: [
      { id: 't0', role: 'user', content: 'sentinel-dragon early mention' },
      { id: 't1', role: 'assistant', content: 'reply one' },
      { id: 't2', role: 'user', content: 'question two' },
      { id: 't3', role: 'assistant', content: 'reply three' },
      { id: 't4', role: 'user', content: 'question four' },
    ],
    cards: [{ id: 'dragon', triggers: 'dragon', content: 'sentinel-card' }],
    cardOverrides: {},
    ...overrides,
  }
}

// REQ-13: the preview matches cards against the turns the next send actually carries, so a trigger outside the recent window fires while memory has not covered its message.
test('a trigger outside the recent window fires while its message is still sent verbatim', () => {
  const uncovered = previewCardIds(convoWith(), null, settings()).has('dragon')
  expect(uncovered, 'memory on, no coverage: trigger in turn 0 still fires').toBe(true)

  const stale = previewCardIds(convoWith({ memoryCount: 0 }), null, settings()).has('dragon')
  expect(stale, 'memory on, zero coverage: same as absent coverage').toBe(true)

  const covered = previewCardIds(convoWith({ memoryCount: 3 }), null, settings()).has('dragon')
  expect(covered, 'memory covers turn 0: trigger no longer fires').toBe(false)

  const memoryOff = previewCardIds(convoWith({ memoryCount: 0 }), null, settings({ use_memory: false })).has('dragon')
  expect(memoryOff, 'memory off: only the last two turns are sent, trigger in turn 0 does not fire').toBe(false)
})

// REQ-13: a workspace has cards and shared prompts but no turns, so its preview lists force-included cards only.
test('a workspace preview has no turns and only force-included cards are active', () => {
  const workspace = {
    messages: [{ id: 's', role: 'system', content: 'sentinel-dragon shared prompt' }],
    cards: [
      { id: 'forced', triggers: 'phoenix', content: 'forced card', force: 'include' },
      { id: 'triggered', triggers: 'dragon', content: 'triggered card' },
    ],
    cardOverrides: {},
  }
  const active = previewCardIds(workspace, null, settings())
  expect(active.has('forced'), 'workspace: force-included card is active without a match').toBe(true)
  expect(active.has('triggered'), 'workspace: system prompt text does not activate a trigger').toBe(false)
})

// REQ-13: a conversation's preview includes workspace cards and the conversation's own cards.
test('workspace cards join the conversation preview against its recent window', () => {
  const workspace = { cards: [{ id: 'shared', triggers: 'dragon', content: 'shared card' }] }
  const active = previewCardIds(convoWith({ cards: [], memoryCount: 3 }), workspace, settings())
  expect(active.has('shared'), 'workspace card: trigger covered by memory does not fire').toBe(false)
  const uncovered = previewCardIds(convoWith({ cards: [] }), workspace, settings())
  expect(uncovered.has('shared'), 'workspace card: trigger in turn 0 fires with no coverage').toBe(true)
})
