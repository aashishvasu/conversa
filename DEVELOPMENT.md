# Development

Technical reference for conversa. See the [README](README.md) for the product overview and container setup.

## Architecture

| Layer | Choice |
|-------|--------|
| Frontend | Vue 3, Vite, Tailwind CSS v4, Reka UI |
| Browser storage | Dexie over IndexedDB |
| Backend | FastAPI and uvicorn |
| Provider SDKs | Anthropic and OpenAI |
| Fetching | httpx, trafilatura, pypdf |

```text
Browser (Vue, IndexedDB)  --HTTPS/SSE-->  FastAPI  --streaming-->  model providers
```

The browser owns conversations, templates, workspaces, documents, images, research records, settings, and usage. The backend owns provider access, public-page fetching, chat streams, active research, and transfer work. Provider API keys come from server configuration.

## Backend

### API and authentication

`backend/main.py` constructs the app and mounts routers from `backend/api/`. `backend/api/sse.py` defines shared event framing.

| Method | Path | Contract |
|--------|------|----------|
| `POST` | `/api/login` | Exchanges `APP_PASSWORD` for a signed token. |
| `POST` | `/api/refresh` | Replaces a valid token. |
| `GET` | `/api/settings` | Returns global defaults and configuration errors. |
| `GET` | `/api/models` | Returns configured models as `{id, label, provider, supports_cache, effort_levels, vision, tools}`. |
| `POST` | `/api/chat` | Starts or attaches to a browser-named chat turn and streams its frames. |
| `GET` | `/api/chat/{turn_id}/stream` | Replays a chat turn and continues with live frames. |
| `DELETE` | `/api/chat/{turn_id}` | Cancels and forgets a chat turn, or acknowledges a collected reply. |
| `POST` | `/api/complete` | Runs a chat payload to completion in the request and returns `{text, usage}`. |
| `POST` | `/api/research/prepare` | Routes a request to chat or returns a structured research brief. |
| `POST` | `/api/research` | Starts or resumes a browser-named research run. |
| `GET` | `/api/research/{id}` | Returns current run state. |
| `GET` | `/api/research/{id}/stream` | Replays events after `?after=<seq>` and tails the run. |
| `DELETE` | `/api/research/{id}` | Cancels a run. |
| `POST` | `/api/research/{id}/ack` | Removes a collected terminal run. |
| `POST` | `/api/transfers` | Stores a conversation or snapshot export for transfer. |
| `POST` | `/api/transfers/retrieve` | Returns the payload for a live transfer phrase. |

`backend/api/auth.py` handles bearer-token validation. Every route except `/api/login` requires a token carrying `exp`. A 401 clears client authentication. `CORS_ORIGINS` allows the separate Vite origin during development. `LOGIN_RATE_LIMIT` defaults to `5/minute`; the counter is per worker because it lives in process memory. Production serves the SPA and API from one origin.

### Configuration

`backend/config/constants.py` holds server tuning values as plain literals, including conversation and research defaults, provider wire versions, retry policy, cache, stream, and transfer limits.
Values that vary per install (provider keys, model catalog, CORS, auth policy) are environment variables listed in `docs/Environment Variables.md`.

### Providers

| Module | Responsibility |
|--------|----------------|
| `backend/providers/registry.py` | Combines provider definitions, resolves model ids and per-model capabilities, creates clients, and prices calls. |
| `backend/providers/dialects.py` | Builds provider requests and maps provider events to conversa frames. |
| `backend/providers/chat.py` | Runs the provider-neutral tool loop and aggregates usage. |
| `backend/providers/tool_use.py` | Translates provider tool calls and results, including hosted-tool evidence. |
| `backend/providers/anthropic.py`, `openai.py`, `deepseek.py`, `hyper.py`, `compatible.py` | Provider definitions and model-specific capabilities. |

Model ids use `provider/model`. Bare ids resolve to Anthropic for saved-data and environment compatibility; `MODELS` adds operator-supplied ids; an entry may end in `@target` to copy a known model's record and price or to apply capability profiles. Provider definitions export `PROVIDER` and are imported explicitly by `registry.py`. An existing dialect needs no new protocol adapter. A new wire protocol needs a stream adapter and a `complete()` branch in `dialects.py`.

A provider module's `CAPABILITIES` holds provider defaults, id-prefix families, and exact-model overrides. `registry.capabilities(provider, model)` merges them in that order into the record the dialect drivers read instead of branching on provider or model name: reasoning format, effort levels (off is one), temperature, app tools, hosted search and fetch, vision, and prompt caching. `registry.py` prices each model, with a fallback for unpriced ids; a provider module may export a pricing function that `cost()` applies in place of the flat token rate. Provider-specific request and event details stay with the dialect implementation.

### Tools and fetching

| Module | Responsibility |
|--------|----------------|
| `backend/tools/conversa_tool.py` | Provider-neutral tool inputs and outputs. |
| `backend/tools/registry.py` | `TOOL_REGISTRY`, enabled-tool resolution, and research-stage tool sets. |
| `backend/tools/runner.py` | Executes calls and enforces per-turn round and call limits. |
| `backend/tools/web.py`, `search.py` | Search and page-reading tools. |
| `backend/tools/fetch.py`, `topic.py` | Public-target validation, page retrieval, caching, extraction, and topic windows. |
| `backend/tools/temporal.py`, `calculator.py`, `units.py`, `random_tool.py` | Local date/time, arithmetic, conversion, and random tools. |

`enabled_tools` is authoritative for chat. Unknown or duplicate names produce HTTP 400. `allow_tools` is read only when `enabled_tools` is absent, for cached clients using the older boolean request shape. Research resolves its stage tools separately from chat settings. A disabled tool is absent from the provider schema.

`fetch.py` accepts public HTTP and HTTPS targets and validates every redirect. It handles HTML, PDF, JSON, and plain text. `PageCache` stores extracted and raw variants separately. `fetch_url` accepts `topic`, `raw`, and `offset`; responses include `totalChars` and `nextOffset` for paging. Search uses Exa, Brave, then SearXNG. `BLOCKED_DOMAINS` applies to every finder.

When a local web tool is unavailable, `providers/chat.py` can use the selected model's corresponding hosted capability for the rest of the turn. Rejected calls do not trigger hosted fallback, and fallback state is tracked per tool. `runner.py` emits artifact frames only for successful opted-in calls; `tool_use.py` normalizes hosted evidence into the same frame shape.

### Research

| Module | Responsibility |
|--------|----------------|
| `backend/api/research.py` | Preparation and run endpoints, event streaming, cancellation, and run limits. |
| `backend/research/runs.py` | Iterative task frontier, coordinator, budgets, breakers, terminal results, and registry-backed runs. |
| `backend/research/gather.py` | Query generation, candidate selection, page reads, and evidence notes. |
| `backend/research/report.py` | Report sections, citation validation, and support verification. |
| `backend/research/state.py` | Checkpoint and run-state representation. |
| `backend/research/parsing.py`, `prompts.py` | Model response parsing and research prompts. |

Preparation uses the conversation's effective chat model. It either returns `answer` for the normal chat path or a structured brief with an objective, deliverable, scope, constraints, and up to three consequential questions. Clarification holds the original turn; accepting the brief starts the run. Completed research reports attached to the request can answer in place when their scope and freshness match.

The browser creates and persists a run id, original input, brief, answers, settings, and checkpoint before starting work. Reusing the id is idempotent. A backend restart can recreate work from the browser checkpoint without replaying completed operations. One active run blocks new sends in its conversation. A run can finish `done`, `partial`, or with an error; both report-bearing terminal states save a document.

Research runs use the shared stream registry and event log. The browser reconnects from the highest observed event sequence and ignores duplicates. It retries acknowledgement of a saved terminal result until the server removes it. A recreated run starts a new event sequence; a restarted run continues the existing one.

Gathering runs bounded waves of tasks. The coordinator updates coverage and can redirect work to verify contradictions. Source, task, call, wave, and elapsed-time limits bound the run; defaults live in `backend/research/runs.py` and `backend/api/research.py`. Provider authentication, credit, and invalid-model failures end the run. Fetch failures remain source-local. Report generation rejects unknown evidence ids and performs one report-wide support check.

### Streams

| Module | Responsibility |
|--------|----------------|
| `backend/streams/log.py` | `EventLog`: an append-only event list whose tails replay from a sequence number and wake on each append. |
| `backend/streams/registry.py` | `Registry`: detached tasks keyed by caller-chosen ids, with cancellation, restart on the same log, and eviction of finished streams. |

A stream is one detached `asyncio` task plus its `EventLog`. Starting an existing id returns the existing stream without running the producer again. The registry records `done`, `error` (with the exception), or `cancelled` and closes the log only after the producer has unwound, so a producer can append final events while handling cancellation. Turning an exception into an event is the caller's job. `restart` reopens a finished stream's log and continues its sequence numbers. Readers call `tail(after, idle)`, which yields every event after `after`, yields `(None, None)` after `idle` silent seconds for keepalives, and ends when the log is closed and drained. Disconnecting a reader does not affect the producer or other readers. Finished streams are evicted after the registry's TTL and beyond its `max_finished` cap, oldest first; running streams are never evicted. Streams live in one process's memory and do not survive a restart, so the server runs as a single worker. The package does not import from `api/`, `providers/`, or `research/`.

### Transfers

`backend/transfers/phrases.py` creates five-word phrases from committed word lists. `backend/transfers/store.py` holds payloads in process memory until expiry. Retrieval leaves a payload available until expiry; unknown and expired phrases both return 404.

## Frontend

### Request assembly

`frontend/src/prompt/payload.js` builds chat requests. `prompt/cards.js` resolves workspace and conversation cards and trigger clauses. `prompt/research-input.js` assembles preparation context.

The system content order is:

1. Workspace system prompts, then conversation system messages, when `send_system_prompt` is enabled.
2. Attached workspace and conversation documents.
3. The artifact evidence policy when tool evidence is in context.
4. Triggered cards.
5. Recalled turns when `use_recall` is enabled.
6. Memory when `use_memory` is enabled.

Comma separates OR clauses in card triggers; `&` joins required terms. Conversation overrides `include` and `skip` change the effective card set without editing workspace cards. With `use_cache`, prompts, system messages, and documents form the stable block; the artifact policy, cards, recall, and memory form the volatile block.

With `structure_system_prompt` enabled, `system` is an object of named parts (`instructions`, `docs`, `summary`, `recall`, `cards`, `evidence`, `preparation`, `runtime`) instead of flat text. The server renders the parts into tagged text in this order: `<runtime>`, `<conversa-policy>`, `<instructions>`, `<docs>`, `<summary>`, `<recall>`, `<cards>`, `<evidence-policy>`, `<preparation>`.

Pinned turns precede the send window, are deduplicated, and bypass `num_messages_to_send`. With memory enabled, the window includes turns after the summary's recorded coverage. Images become provider image blocks on their original turns. Recall selects up to three dropped turns by token overlap with the latest user message and returns them in chronological order.

`state/settings.js` resolves per-conversation values against global defaults. The Tools tabs control the master switch and individual tools. `enabledTools()` builds the chat allowlist when `research/orchestration.js` assembles the turn; utility-model calls use an empty allowlist.

### State and persistence

`frontend/src/state/persistence.js` owns the shared reactive state, the Dexie tables, and the debounced writes. Writes also flush best-effort on `pagehide` and when the document turns `hidden`. The browser does not guarantee that asynchronous IndexedDB writes commit during teardown. `state/store.js` is the public facade. It re-exports the settings operations, owns the model cache, and runs `initStore()`. Export covers user-owned records only. The server owns the model cache, and the app refetches it after login. Snapshots never carry authentication tokens.

See [Data Model](docs/Data%20Model.md) for the tables, indexes, record shapes, loading rules, and export versions.

`gcDocs()` deletes a document when no conversation or workspace references it. `gcImages()` deletes an image when no message references it.

`state/snapshot.js` owns export, merge import, restore, and validation. Export covers the full archive and one conversation. Merge import adds records that the browser does not have. An imported conversation with a duplicate id gets new ids, so both copies survive. Merge import skips a duplicate document, workspace, run, or image. Restore clears the browser tables and writes the new rows in one transaction. A failed restore leaves the existing data unchanged. Raise `SNAPSHOT_VERSION` when a change needs a migration, or when an older reader could lose data. Then add a row to the version table in [Data Model](docs/Data%20Model.md).

`state/migrate-keyval.js` migrates data from the old key-value layout. It runs once inside `initStore()`, before any table read. It applies the record fixups in the same pass. It deletes the old database after the row counts match.

### Frontend modules

| Path | Responsibility |
|------|----------------|
| `App.vue` | Application assembly, authentication state, and pane routing. |
| `api/client.js` | HTTP, SSE, authentication, chat, research, and transfer calls. |
| `state/persistence.js`, `state/store.js` | Shared IndexedDB state and public state API. |
| `state/db.js` | Declares Dexie database and the table schema. |
| `state/migrate-keyval.js` | Converts records from the old key-value layout. |
| `state/reload.js` | Flushes writes and reloads on a Dexie version change. |
| `state/conversations.js`, `workspaces.js` | Conversation, template, and workspace records. |
| `state/docs.js`, `snapshot.js` | Documents, images, garbage collection, import, export, and restore. |
| `state/runs.js`, `usage.js` | Browser research records, finalization, and usage accounting. |
| `state/settings.js` | Global settings row and its operations, effective overrides, and tool catalog. |
| `prompt/` | Request assembly, cards, artifacts, and research preparation input. |
| `chat/` | Chat turn frame handling, reconnection, and lifecycle coordination. |
| `research/orchestration.js`, `lifecycle.js`, `coordinator.js` | Chat request assembly, preparation routing, research lifecycle, replay position, and acknowledgement. |
| `jobs/` | Memory summaries, titles, and shared utility-model calls. |
| `views/ChatPane.vue`, `views/Sidebar.vue`, `views/UsagePane.vue` | Main chat, navigation, and usage screens. |
| `components/` | Message display, settings, context panels, documents, research, notifications, and transfers. |
| `composables/` | Image attachment, auto-scroll, textarea sizing, and chat stream visibility handling. |
| `utils/` | Markdown, formatting, preferences, confirmation, notifications, themes, transfer phrases, and the service worker. |
| `i18n/index.js`, `locales/` | EFIGS interface strings and locale setup. |
| `styles/style.css` | Theme tokens and shared styles. |

`prompt/artifacts.js` serializes tool evidence into later model context and adds the trust instruction when evidence is present. The chat turn coordinator moves backend artifact frames onto the assistant message's `artifacts`; memory and recall retain the evidence with that message. Editing an assistant message's text or role clears its artifacts, and cancelling an edit keeps them.

`jobs/memory.js` refreshes the summary after assistant replies. It summarizes `summarize_n` turns above the send window and records the covered message count; the request builder sends later turns verbatim.

`utils/pwa.js` registers the service worker through `virtual:pwa-register/vue`. Vite precaches the app shell and disables runtime caching. `/api` is excluded from navigation fallback so SSE remains a stream. The worker waits for the Global Settings reload action; IndexedDB is flushed before reload, and the action is disabled when no update is waiting.

## Local development

Run the backend and frontend separately. Vite proxies `/api` to port 8000.

Backend:

```sh
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
cp .env.example .env
.venv/Scripts/python -m uvicorn main:app --reload --port 8000
```

Use `.venv/bin/python` on Unix. Set `APP_PASSWORD` and at least one provider key in `backend/.env`.

Frontend:

```sh
cd frontend
pnpm install
pnpm dev
```

Production build:

```sh
pnpm --dir frontend build
```

## Checks

Tests live in `backend/tests/` and `frontend/tests/`.

Backend, using the venv from local development:

```sh
cd backend
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest tests
```

Frontend:

```sh
pnpm --dir frontend test
```

## Container

`Containerfile` builds the frontend, copies `frontend/dist/` into `backend/static/`, and starts the backend. Files in `frontend/public/` ship with the built app.
