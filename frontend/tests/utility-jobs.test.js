import { test, expect } from 'vitest'
import { insertGeneratedCards } from '../src/prompt/cardMutations.js'
import { parseGeneratedCards } from '../src/prompt/cards.js'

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