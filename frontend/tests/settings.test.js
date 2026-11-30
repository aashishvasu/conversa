import { expect, test } from 'vitest'
import { clampEffort, effectiveSettings } from '../src/state/settings.js'
import {
  cacheModels,
  globalSettings,
  modelSupportsCache,
  modelSupportsTools,
  modelSupportsVision,
  persistGlobal,
  resetGlobalSettings,
  setGlobalSettings,
} from '../src/state/store.js'

// SET-4: a conversation setting overrides the global default, including when set to off; an unset one falls back.
test('conversation settings override defaults and unset settings inherit them', () => {
  setGlobalSettings({
    model: 'sentinel-global-model',
    use_memory: true,
    temperature: 0.7,
    utility_model: 'sentinel-global-utility',
    effort: 'high',
  })
  const owner = {
    settings: {
      model: 'sentinel-conversation-model',
      use_memory: false,
      utility_model: null,
      effort: '',
    },
  }

  const effective = effectiveSettings(owner, ['model', 'use_memory', 'temperature', 'utility_model', 'effort'])
  expect(effective.model, 'conversation model overrides global model').toBe('sentinel-conversation-model')
  expect(effective.use_memory, 'explicit off overrides enabled global default').toBe(false)
  expect(effective.temperature, 'unset temperature falls back to global default').toBe(0.7)
  expect(effective.utility_model, 'null utility model falls back to global default').toBe('sentinel-global-utility')
  expect(effective.effort, 'empty effort overrides global effort').toBe('')
})

// SET-7: with no capability record for a model, the app assumes it supports caching, vision, and tools.
test('missing model capabilities default to supported', () => {
  cacheModels([
    { id: 'sentinel-known-model', supports_cache: false, vision: false, tools: false },
  ])

  expect(modelSupportsCache('sentinel-unknown-model'), 'missing cache capability defaults to supported').toBe(true)
  expect(modelSupportsVision('sentinel-unknown-model'), 'missing vision capability defaults to supported').toBe(true)
  expect(modelSupportsTools('sentinel-unknown-model'), 'missing tools capability defaults to supported').toBe(true)
  expect(modelSupportsCache('sentinel-known-model'), 'explicit cache capability remains authoritative').toBe(false)
  expect(modelSupportsVision('sentinel-known-model'), 'explicit vision capability remains authoritative').toBe(false)
  expect(modelSupportsTools('sentinel-known-model'), 'explicit tools capability remains authoritative').toBe(false)
})

// SET-8: resetting global settings restores the server defaults.
test('resetting global settings restores the server defaults', () => {
  const defaults = { model: 'sentinel-server-default', temperature: 0.25, use_memory: false }
  setGlobalSettings(defaults)
  globalSettings.value = { ...globalSettings.value, model: 'sentinel-saved-model', saved_only: true }
  persistGlobal()

  resetGlobalSettings()

  expect(globalSettings.value.model, 'reset restores the server model').toBe(defaults.model)
  expect(globalSettings.value.temperature, 'reset restores the server temperature').toBe(defaults.temperature)
  expect(globalSettings.value.use_memory, 'reset restores the server boolean default').toBe(defaults.use_memory)
  expect(Object.hasOwn(globalSettings.value, 'saved_only'), 'reset removes user-only settings').toBe(false)
})

// SET-5
test('effort clamps to a supported level', async () => {
  const { vi } = await import('vitest')
  vi.resetModules()
  const { clampEffort: clamp } = await import('../src/state/settings.js')
  const cases = [
    ['nearest at or below', ['low', 'medium', 'high'], 'max', 'high'],
    ['nearest lower', ['low', 'medium'], 'high', 'medium'],
    ['candidates on both sides', ['low', 'max'], 'high', 'low'],
    ['lowest fallback', ['medium', 'high', 'max'], 'low', 'medium'],
    ['off only', [''], 'high', ''],
    ['requested off available', ['', 'low'], '', ''],
    ['requested off unavailable', ['low', 'high'], '', 'low'],
  ]
  for (const [name, levels, requested, expected] of cases) {
    expect(clamp(levels, requested), name).toBe(expected)
  }
})
