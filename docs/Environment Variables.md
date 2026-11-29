# Environment variables

Set these as environment variables when you start the backend container or local server. Most are optional.

| Variable | Required | Default | What it does |
|----------|----------|---------|--------------|
| `ANTHROPIC_API_KEY` | at least one provider | _(none)_ | Anthropic key. Stays on the server. |
| `OPENAI_API_KEY` | at least one provider | _(none)_ | OpenAI key. Stays on the server. |
| `DEEPSEEK_API_KEY` | at least one provider | _(none)_ | DeepSeek key. Stays on the server. |
| `HYPER_API_KEY` | at least one provider | _(none)_ | Hyper key. Stays on the server. |
| `OPENAI_COMPATIBLE_API_KEY` | one provider | _(none)_ | Key for one generic chat.completions endpoint. Requires `OPENAI_COMPATIBLE_BASE_URL`. |
| `OPENAI_COMPATIBLE_BASE_URL` | with compatible key | _(none)_ | Base URL for that endpoint, for example `https://api.moonshot.ai/v1`. |
| `APP_PASSWORD` | **yes** | _(none)_ | The password used to log in. |
| `JWT_SECRET` | no | random | Signs login tokens. A fixed value keeps sessions valid across restarts. |
| `TOKEN_TTL_SECONDS` | no | `604800` | How long a login lasts. |
| `LOGIN_RATE_LIMIT` | no | `5/minute` | Login attempts allowed per client IP. Format: `<count>/<second|minute|hour|day>`. |
| `DEFAULT_MODEL` | no | `claude-sonnet-5` | Model new conversations start with. |
| `DEFAULT_UTILITY_MODEL` | no | `claude-haiku-4-5` | Cheap model used for auto-titling and memory. |
| `EXA_API_KEY` | no | _(none)_ | [Exa](https://exa.ai) key. Chat and research searches try Exa first. |
| `BRAVE_API_KEY` | no | _(none)_ | [Brave Search](https://brave.com/search/api/) key. Used when Exa is absent or fails. |
| `SEARXNG_URL` | no | _(none)_ | Base URL of a self-hosted SearXNG instance (`format=json` must be enabled in its settings.yml). Used after Exa and Brave. |
| `MODELS` | no | _(none)_ | **Extra** models to offer, as `provider/id:Label,id:Label`, appended to the built-in list. The label is optional. The provider is optional and defaults to `anthropic`, so `claude-opus-5` and `anthropic/claude-opus-5` mean the same model; every other provider's ids need its prefix (`openai/`, `deepseek/`, `compatible/`). An entry may end in `@target`: a known model id whose record and price it copies, or profiles joined with `+` (`tools`, `vision`, `reasoning`). A profile sets only what it names; the rest inherits. An unknown target is a configuration error. Models older than Claude 4.6 use an earlier thinking format; add a per-model `CAPABILITIES` entry for them in `backend/providers/anthropic.py`. |
| `CORS_ORIGINS` | no | `*` | Dev-only comma-separated origins allowed by the backend. Production serves the SPA and API from one origin. |

> [!NOTE]
> Most default settings that Conversa uses can be found in [backend/config/constants.py](../backend/config/constants.py).