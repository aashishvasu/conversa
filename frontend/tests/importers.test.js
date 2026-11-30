import { expect, test } from 'vitest'
import chats from './fixtures/nextchat-chats.json' with { type: 'json' }
import edges from './fixtures/nextchat-edges.json' with { type: 'json' }
import maskBackup from './fixtures/nextchat-mask.json' with { type: 'json' }
import { convertImport } from '../src/state/importers.js'

// IMP-1: a NextChat backup imports sessions, templates, dates, memory and pinned context; unsupported content is reported or omitted.
test('NextChat backups import supported sessions and report dropped content', () => {
  const source = structuredClone(chats)
  source['access-control'].accessCode = 'sentinel-secret-access-code'
  source['access-control'].openaiApiKey = 'sentinel-secret-api-key'
  const result = convertImport(source, ['claude-opus-4-20250514'])
  const find = (id) => result.data.conversations.find((conversation) => conversation.id === id)
  const imported = find('fixture-chat-2')
  const original = source['chat-next-web-store'].sessions.find((session) => session.id === 'fixture-chat-2')

  expect(imported, 'non-empty session becomes a conversation').toBeDefined()
  expect(imported.messages[0].role, 'system turn comes first').toBe('system')
  expect(imported.messages[0].content.includes('Fixture system message.'), 'system context is kept').toBe(true)
  expect(imported.messages.slice(1).map((message) => message.id), 'session turns keep their order').toEqual(original.messages.map((message) => message.id))
  expect(imported.messages.slice(1).map((message) => message.role), 'session roles keep their order').toEqual(original.messages.map((message) => message.role))

  expect(find('fixture-chat-1'), 'empty session is skipped').toBeUndefined()
  expect(result.report.sessionsSkipped, 'skipped sessions are reported').toBeGreaterThan(0)

  const deployed = find('fixture-chat-2')
  const notDeployed = find('fixture-chat-3')
  expect(deployed.settings.model, 'deployed model is retained').toBe('claude-opus-4-20250514')
  expect(Object.hasOwn(notDeployed.settings, 'model'), 'model absent from the deployment is omitted').toBe(false)

  const firstTurn = imported.messages[1]
  expect(firstTurn.createdAt, 'day-month-year date is parsed').toBe(new Date(2025, 7, 13, 13, 2, 3).getTime())

  const pinnedSource = source['chat-next-web-store'].sessions.find((session) => session.id === 'fixture-chat-7')
  const pinnedConversation = find('fixture-chat-7')
  const expectedPinned = pinnedSource.mask.context.filter((message) => message.role !== 'system')
  const pinned = pinnedConversation.messages.filter((message) => message.pinned)
  expect(pinned.map((message) => message.content), 'persona examples remain pinned in context order').toEqual(expectedPinned.map((message) => message.content))
  for (const message of pinned) expect(message.pinned, 'persona example remains pinned').toBe(true)
  expect(pinnedConversation.memory, 'memory summary is retained').toBe(pinnedSource.memoryPrompt)
  expect(pinnedConversation.memoryCount, 'memory coverage includes pinned examples').toBe(pinned.length + pinnedSource.lastSummarizeIndex)

  expect(find('fixture-chat-6').messages.some((message) => message.id === 'fixture-chat-6-message-1'), 'non-streaming turn in a partially streamed session is retained').toBe(true)
  expect(find('fixture-chat-6').messages.some((message) => message.id === 'fixture-chat-6-message-2'), 'streaming turn is dropped').toBe(false)
  expect(result.report.sessionsSkipped, 'empty session is counted').toBe(1)
  expect(result.report.messagesSkipped, 'streaming message is counted as dropped').toBe(1)
  expect(result.report.toolsDropped, 'dropped tool calls are counted').toBe(2)
  const importedText = JSON.stringify(result.data)
  expect(importedText.includes('sentinel-secret-access-code'), 'access code is absent from imported data').toBe(false)
  expect(importedText.includes('sentinel-secret-api-key'), 'API key is absent from imported data').toBe(false)
  expect(importedText.includes('"accessCode"'), 'access-code field is absent from imported data').toBe(false)
  expect(importedText.includes('"openaiApiKey"'), 'API-key field is absent from imported data').toBe(false)

  const edgeResult = convertImport(edges, [])
  const edgeConversation = edgeResult.data.conversations.find((conversation) => conversation.id === 'fixture-edge-2')
  expect(edgeConversation.messages.some((message) => message.id === 'fixture-edge-2-message-1'), 'non-streaming turn in edge session is retained').toBe(true)
  expect(edgeConversation.messages.some((message) => message.id === 'fixture-edge-2-message-2'), 'streaming turn in edge session is dropped').toBe(false)
  expect(edgeResult.report.toolsDropped, 'edge fixture tool calls are reported').toBe(2)

  const maskResult = convertImport(maskBackup, [])
  const template = maskResult.data.conversations.find((conversation) => conversation.isTemplate)
  expect(template, 'mask without history becomes a template').toBeDefined()
  expect(template.messages.length, 'template retains its system turn').toBe(1)
  expect(template.messages[0].content.includes('Fixture system message.'), 'template retains its system context').toBe(true)
  expect(maskResult.report.templates, 'template count is reported').toBe(1)

  expect(convertImport({ version: 1, conversations: [] }), 'conversa export is not treated as NextChat').toBeNull()
  expect(convertImport({ 'chat-next-web-store': { sessions: 'malformed' } }), 'malformed lookalike is rejected').toBeNull()
})
