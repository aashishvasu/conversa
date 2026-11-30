import { afterEach, beforeEach, expect, test } from 'vitest'
import { authed, discardResearch, fetchModels, fetchSettings, getToken, login, retrieveTransfer } from '../src/api/client.js'

// Node has no localStorage; this plain object stands in for the browser store.
let store
const realFetch = global.fetch

beforeEach(() => {
  store = new Map()
  globalThis.localStorage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => { store.set(k, String(v)) },
    removeItem: (k) => { store.delete(k) },
  }
})

afterEach(() => {
  delete globalThis.localStorage
  global.fetch = realFetch
})

const jsonResponse = (body, status = 200) => ({ status, ok: status < 300, json: async () => body })

// AUTH-5: on a 401 from any API call, the browser client drops its stored token.
test('a 401 from any API call drops the stored token', async () => {
  const calls = [
    ['fetchSettings', () => fetchSettings()],
    ['fetchModels', () => fetchModels()],
    ['retrieveTransfer', () => retrieveTransfer('two word phrase here')],
    ['discardResearch', () => discardResearch('run-id')],
  ]
  for (const [name, call] of calls) {
    let response = jsonResponse({ token: 'fake-token' })
    global.fetch = async () => {
      const r = response
      response = jsonResponse({}, 401)
      return r
    }
    await login('password')
    authed.value = true
    expect(getToken(), `${name}: precondition`).toBe('fake-token')
    await expect(call(), name).rejects.toThrow()
    expect(getToken(), name).toBe('')
    expect(authed.value, name).toBe(false)
  }
})