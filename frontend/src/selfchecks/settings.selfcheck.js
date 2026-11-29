// Run: node src/selfchecks/settings.selfcheck.js.
// Covers the settings surface: key registration, the tool switch -> enabled_tools mapping, and the payload contract.
import assert from 'node:assert'
import { globalSettings } from '../state/store.js'
import { clampEffort, effectiveSettings, enabledTools, SETTING_KEYS, TOOL_FIELDS } from '../state/settings.js'
import { chatRequest, utilityRequest } from '../prompt/request.js'

// Every tool switch is a registered setting, and the backend schema names are fixed.
assert.deepEqual(TOOL_FIELDS.map((f) => f.key), ['tool_web_search', 'tool_fetch_url', 'tool_datetime', 'tool_calculator', 'tool_random'])
assert.deepEqual(TOOL_FIELDS.map((f) => f.tool), ['search_web', 'fetch_url', 'datetime', 'calculator', 'random'])
for (const field of TOOL_FIELDS) assert.ok(SETTING_KEYS.includes(field.key), `${field.key} must be in SETTING_KEYS`)
assert.ok(SETTING_KEYS.includes('tools_enabled'), 'the master switch must be in SETTING_KEYS')

const allOn = {
  tools_enabled: true, tool_web_search: true, tool_fetch_url: true,
  tool_datetime: true, tool_calculator: true, tool_random: true,
}
assert.deepEqual(enabledTools(allOn), ['search_web', 'fetch_url', 'datetime', 'calculator', 'random'], 'all on sends every schema in field order')
assert.deepEqual(enabledTools({ ...allOn, tools_enabled: false }), [], 'master off sends nothing')
assert.deepEqual(enabledTools({ ...allOn, tool_fetch_url: false, tool_random: false }), ['search_web', 'datetime', 'calculator'], 'an off switch drops only its own schema')
assert.deepEqual(enabledTools({}), [], 'missing keys send nothing')
assert.deepEqual(enabledTools(null), [])

// Pure: the settings object is never mutated.
const frozen = { tools_enabled: true, tool_web_search: true, tool_calculator: true }
enabledTools(frozen)
assert.deepEqual(frozen, { tools_enabled: true, tool_web_search: true, tool_calculator: true })

// A conversation missing the keys inherits the global values; an explicit false override wins over a true global.
globalSettings.value = { ...allOn, tool_datetime: false }
const inherited = effectiveSettings({ settings: {} })
assert.equal(inherited.tool_web_search, true, 'missing conversation keys inherit the global value')
assert.equal(inherited.tool_datetime, false)
assert.deepEqual(enabledTools(inherited), ['search_web', 'fetch_url', 'calculator', 'random'])
const overridden = effectiveSettings({ settings: { tool_web_search: false, tools_enabled: true } })
assert.equal(overridden.tool_web_search, false, 'a false override is respected, not read as inherit')
assert.equal(overridden.tool_fetch_url, true, 'unset keys still inherit')
assert.deepEqual(enabledTools(overridden), ['fetch_url', 'calculator', 'random'])
// An old conversation snapshot without any tool keys rides on the server-seeded global defaults.
globalSettings.value = { model: 'm' }
assert.deepEqual(enabledTools(effectiveSettings({ settings: {} })), [], 'no tool keys anywhere sends nothing')

// Payload contract: the chat turn fixes its tool selection at assembly time; utility jobs stay tool-free.
// Behavioral assertions on the pure request builders replace source greps.
const convo = { messages: [{ role: 'user', content: 'hello' }] }
const base = { model: 'm', temperature: 1, max_tokens: 10, num_messages_to_send: 1, send_system_prompt: true }
const chat = chatRequest(convo, { ...base, ...allOn })
assert.deepEqual(chat.enabled_tools, ['search_web', 'fetch_url', 'datetime', 'calculator', 'random'], 'the chat payload carries the enabled tool list read once at assembly')
assert.ok(!('allow_tools' in chat), 'the legacy allow_tools flag is gone from chat sends')
const chatOff = chatRequest(convo, { ...base, ...allOn, tools_enabled: false })
assert.deepEqual(chatOff.enabled_tools, [], 'the master switch empties the chat tool list')
const util = utilityRequest({ model: 'm', messages: [] })
assert.deepEqual(util.enabled_tools, [], 'utility jobs send an empty tool list')
assert.ok(!('allow_tools' in util), 'the legacy allow_tools flag is gone from utility sends')

assert.ok(SETTING_KEYS.includes('research_min_sources'), 'research_min_sources must be in SETTING_KEYS')
assert.ok(SETTING_KEYS.includes('research_max_sources'), 'research_max_sources must be in SETTING_KEYS')

// Effort clamping: coercion is pure and deterministic, so a stored level the current model lacks still
// sends a level that model accepts (the helper never mutates the stored value).
assert.equal(clampEffort(['low', 'medium', 'high'], ''), 'low', 'off not listed degrades to the lowest non-off level')
assert.equal(clampEffort(['', 'low', 'high'], ''), '', 'off passes through when the model lists it')
assert.equal(clampEffort(['low', 'medium', 'high'], 'medium'), 'medium', 'a supported level is unchanged')
assert.equal(clampEffort(['low', 'medium'], 'high'), 'medium', 'an unsupported level clamps to the highest supported one at or below it')
assert.equal(clampEffort(['low', 'high'], 'medium'), 'low', 'a target a level below the request still clamps down, never up')
assert.equal(clampEffort(['medium', 'high'], 'low'), 'medium', 'when no supported level is at or below, the lowest supported one wins')
assert.equal(clampEffort([], 'high'), '', 'a model with no reasoning levels degrades to off')
assert.equal(clampEffort(['', 'high'], 'medium'), 'high', 'an off placeholder in the levels list is ignored and never becomes the fallback')

// Backend and frontend clamps agree on identical cases (the same list lives in
// backend/selfchecks/providers.py as _FE_CASES; keep them in sync).
const sharedEffortCases = [
  [['', 'low', 'medium', 'high'], '', ''],
  [['low', 'medium', 'high'], '', 'low'],
  [['', 'low', 'high'], 'medium', 'low'],
  [['low', 'medium', 'high'], 'high', 'high'],
  [[''], 'low', ''],
  [['medium', 'high'], 'low', 'medium'],
  [['', 'low', 'high', 'max'], '', ''],
  [['low', 'high'], '', 'low'],
]
for (const [levels, effort, wanted] of sharedEffortCases) {
  assert.equal(clampEffort(levels, effort), wanted, `shared clamp case ${JSON.stringify(levels)} ${effort}`)
}

console.log('settings selfcheck OK')