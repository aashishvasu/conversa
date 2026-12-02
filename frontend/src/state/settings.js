import { ref } from 'vue'
import { isLoaded, markMetaWrite, scheduleFlush } from './persistence.js'
import { conversations, createConversation, currentId } from './conversations.js'

// The settings surface: which keys exist per owner, and how an owner resolves against the global defaults.

// Research preferences are global defaults with per-conversation overrides.
// A run snapshots their effective values when it starts.
export const RESEARCH_KEYS = [
  'research_search_model',
  'research_note_model',
  'research_report_model',
  'research_depth',
  'research_min_sources',
  'research_max_sources',
]

export const SETTING_KEYS = [
  'model',
  'temperature',
  'num_messages_to_send',
  'send_system_prompt',
  'structure_system_prompt',
  'max_tokens',
  'effort',
  'utility_model',
  'use_memory',
  'summarize_n',
  'use_recall',
  'use_cache',
  ...RESEARCH_KEYS,
  'tools_enabled',
  'tool_web_search',
  'tool_fetch_url',
  'tool_datetime',
  'tool_calculator',
  'tool_random',
  'tool_max_rounds',
  'tool_max_calls',
]

export const RESEARCH_MODEL_FIELDS = [
  { key: 'research_search_model', labelKey: 'research.searchModel' },
  { key: 'research_note_model', labelKey: 'research.notesModel' },
  { key: 'research_report_model', labelKey: 'research.reportModel' },
]

export const TOOL_FIELDS = [
  { key: 'tool_web_search', tool: 'search_web', labelKey: 'settings.toolWebSearch', helpKey: 'settings.toolWebSearchHelp' },
  { key: 'tool_fetch_url', tool: 'fetch_url', labelKey: 'settings.toolFetchUrl', helpKey: 'settings.toolFetchUrlHelp' },
  { key: 'tool_datetime', tool: 'datetime', labelKey: 'settings.toolDatetime' },
  { key: 'tool_calculator', tool: 'calculator', labelKey: 'settings.toolCalculator' },
  { key: 'tool_random', tool: 'random', labelKey: 'settings.toolRandom' },
]

// The one definition of the thinking-effort lever, rendered by the composer toolbar and both settings panels.
// Values go to the API as output_config.effort, and the backend maps them to token budgets for pre-4.6 models.
// Adding a level here surfaces it in all three places. Anthropic also has 'xhigh' which remains unadded.
export const EFFORT_LEVELS = ['', 'low', 'medium', 'high', 'max']

export const globalSettings = ref(null)
let savedGlobal = null
let serverDefaults = null

export function persistGlobal() {
  savedGlobal = { ...globalSettings.value }
  markMetaWrite('global', savedGlobal)
  scheduleFlush()
}
export function resetGlobalSettings() {
  savedGlobal = null
  globalSettings.value = { ...serverDefaults }
  if (isLoaded()) {
    markMetaWrite('global', null)
    scheduleFlush()
  }
}
export function setGlobalSettings(defaults) {
  serverDefaults = { ...defaults }
  // Server defaults seed any missing keys; the user's saved edits win.
  globalSettings.value = { ...serverDefaults, ...(savedGlobal || {}) }
  if (currentId.value) return
  // Open the first real conversation, never a template; if there are none, start fresh.
  currentId.value = conversations.value[0]?.id
  if (!currentId.value) createConversation()
}
// The saved global row read from storage at boot; exports write this, not the merged working value.
export function applySavedGlobal(saved) {
  savedGlobal = saved
}
export function savedGlobalSettings() {
  return savedGlobal
}
// restoreData writes the meta.global row inside its own transaction, so this callback only updates the in-memory saved settings.
export function applyRestoredSettings(settings) {
  savedGlobal = settings
  if (globalSettings.value) globalSettings.value = { ...globalSettings.value, ...(savedGlobal || {}) }
}

// A per-owner override falls back to the global default per key.
// `??` so an explicit false/0 override is respected; only null/undefined inherits.
// `owner` is normally a conversation; a run carries its own completed snapshot.
export function effectiveSettings(owner, keys = SETTING_KEYS) {
  const g = globalSettings.value || {}
  const out = {}
  for (const k of keys) out[k] = owner?.settings?.[k] ?? g[k]
  return out
}

// Coerce a requested effort to a level a model supports; the off '' resolves only when listed. An off
// request becomes '' when the model lists it, else the lowest non-off level, else '' when there are
// none. A non-off request never becomes off unless the model has no non-off levels; otherwise an
// unsupported level becomes the highest supported one at or below it, or the lowest if none is at or
// below. Mirrors the backend clamp_effort.
export function clampEffort(levels, effort) {
  const rank = (level) => EFFORT_LEVELS.indexOf(level)
  const nonOff = levels.filter((level) => rank(level) > rank(''))
  if (!effort) {
    if (levels.includes('')) return ''
    return nonOff.length > 0 ? nonOff[0] : ''
  }
  if (nonOff.length === 0) return ''
  if (nonOff.includes(effort)) return effort
  const target = rank(effort)
  const ordered = [...nonOff].sort((a, b) => rank(a) - rank(b))
  const atOrBelow = ordered.filter((level) => rank(level) <= target)
  return atOrBelow.length >= 1 ? atOrBelow[atOrBelow.length - 1] : ordered[0]
}

export function enabledTools(settings) {
  if (!settings?.tools_enabled) return []
  return TOOL_FIELDS.filter((field) => settings[field.key]).map((field) => field.tool)
}