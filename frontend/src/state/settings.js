import { globalSettings } from './store.js'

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
  { key: 'tool_web_search', tool: 'search_web' },
  { key: 'tool_fetch_url', tool: 'fetch_url' },
  { key: 'tool_datetime', tool: 'datetime' },
  { key: 'tool_calculator', tool: 'calculator' },
  { key: 'tool_random', tool: 'random' },
]

// The one definition of the thinking-effort lever, rendered by the composer toolbar and both settings panels.
// Values go to the API as output_config.effort, and the backend maps them to token budgets for pre-4.6 models.
// Adding a level here (Anthropic also has 'xhigh' and 'max') surfaces it in all three places.
// Values stored under the legacy thinking_budget key are ignored.
export const EFFORT_LEVELS = ['', 'low', 'medium', 'high']

// A per-owner override falls back to the global default per key.
// `??` so an explicit false/0 override is respected; only null/undefined inherits.
// `owner` is normally a conversation; a run carries its own completed snapshot.
export function effectiveSettings(owner, keys = SETTING_KEYS) {
  const g = globalSettings.value || {}
  const out = {}
  for (const k of keys) out[k] = owner?.settings?.[k] ?? g[k]
  return out
}

// Coerce a requested effort to the closest level a model supports. '' (off) always passes through and a
// model with no reasoning levels degrades to off; otherwise an unsupported level becomes the highest
// supported one at or below it, or the lowest supported one if none is at or below. `levels` may carry
// the off '' itself; rank from EFFORT_LEVELS ignores it.
export function clampEffort(levels, effort) {
  if (!effort) return ''
  const rank = (level) => EFFORT_LEVELS.indexOf(level)
  const supported = levels.filter((level) => rank(level) > rank(''))
  if (supported.length === 0) return ''
  if (supported.includes(effort)) return effort
  const target = rank(effort)
  const ordered = [...supported].sort((a, b) => rank(a) - rank(b))
  const atOrBelow = ordered.filter((level) => rank(level) <= target)
  return atOrBelow.length >= 1 ? atOrBelow[atOrBelow.length - 1] : ordered[0]
}

export function enabledTools(settings) {
  if (!settings?.tools_enabled) return []
  return TOOL_FIELDS.filter((field) => settings[field.key]).map((field) => field.tool)
}