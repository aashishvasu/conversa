"""Server tuning defaults, shared across backend modules."""

DEFAULT_TEMPERATURE = 1.0
DEFAULT_NUM_MESSAGES = 20
DEFAULT_SEND_SYSTEM_PROMPT = True
DEFAULT_STRUCTURE_SYSTEM_PROMPT = False
DEFAULT_MAX_TOKENS = 4096
DEFAULT_EFFORT = ""
DEFAULT_USE_MEMORY = False
DEFAULT_SUMMARIZE_N = 20
DEFAULT_USE_RECALL = False
# Prompt caching, off by default.
# A write costs 1.25x and the entry expires in minutes, so it pays back only in a conversation you keep sending to.
# It also needs a workspace prompt or docs large enough to clear the ~1024-token minimum.
DEFAULT_USE_CACHE = False
# Tool defaults: the master switch and each of the five tools, all on unless the operator turns one off.
DEFAULT_TOOLS_ENABLED = True
DEFAULT_TOOL_WEB_SEARCH = True
DEFAULT_TOOL_FETCH_URL = True
DEFAULT_TOOL_DATETIME = True
DEFAULT_TOOL_CALCULATOR = True
DEFAULT_TOOL_RANDOM = True
DEFAULT_TOOL_MAX_ROUNDS = 4
DEFAULT_TOOL_MAX_CALLS = 16

DEFAULT_RESEARCH_DEPTH = 5
RESEARCH_MIN_SOURCES = 8
RESEARCH_MAX_SOURCES = 24
RESEARCH_MIN_EVIDENCE = 8
RESEARCH_MAX_SECONDS = 900.0
RESEARCH_MAX_WAVES = 8
RESEARCH_MAX_TASKS = 18
RESEARCH_MAX_CALLS = ""
MAX_ACTIVE_RUNS = 2
RESEARCH_RESULT_TTL = 3600

WEB_SEARCH_TOOL_VERSION = "web_search_20250305"
WEB_FETCH_TOOL_VERSION = "web_fetch_20250910"
WEB_FETCH_BETA = "web-fetch-2025-09-10"
OPENAI_WEB_SEARCH_TOOL = "web_search"

API_MAX_RETRIES = 5
FETCH_CACHE_TTL_SECONDS = 1800.0
# Detached chat replies: a finished, uncollected reply is kept this long, and at most this many are kept.
CHAT_STREAM_TTL_SECONDS = 600.0
CHAT_MAX_FINISHED_STREAMS = 20
TRANSFER_TTL = 3600.0
TRANSFER_MAX_ENTRY_BYTES = 10000000
TRANSFER_MAX_TOTAL_BYTES = 50000000
TRANSFER_MAX_ENTRIES = 32
