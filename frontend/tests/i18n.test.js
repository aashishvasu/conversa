import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'

function readLocale(name) {
  return JSON.parse(readFileSync(new URL(`../src/locales/${name}.json`, import.meta.url), 'utf8'))
}

function leaves(value, prefix = '', output = {}) {
  for (const [key, item] of Object.entries(value)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (item && typeof item === 'object' && !Array.isArray(item)) leaves(item, path, output)
    else output[path] = item
  }
  return output
}

function placeholders(text) {
  return (text.match(/\{[^{}]+\}/g) || []).sort()
}

// I18N-1: every locale has every English key, non-blank, with the same placeholders.
test('every locale has the English keys and placeholders', () => {
  const english = leaves(readLocale('en-GB'))
  const locales = ['en-GB', 'de', 'es', 'fr', 'it']

  for (const locale of locales) {
    const translated = leaves(readLocale(locale))
    for (const [key, source] of Object.entries(english)) {
      const name = `${locale}.${key}`
      const value = translated[key]
      expect(typeof value, `${name}: key exists as text`).toBe('string')
      expect(value.trim().length, `${name}: text is non-blank`).toBeGreaterThan(0)
      expect(placeholders(value), `${name}: placeholders match English`).toEqual(placeholders(source))
    }
  }
})
