# Subscription execution contract

Goal: use the locally signed-in official CLIs, without extracting tokens, changing
their credential stores or silently falling back to separately billed API calls.
Local/private CEO application only. Phase 1 consultation; repository execution
is still not enabled. Defaults use Codex ChatGPT subscription.

## Shared contracts

- Agent.engine field choices `default`, `codex`, `claude`, `opencode`, `api`,
  default `default`. Default resolves settings.LLM_ENGINE (`codex` default).
- Execution.engine immutable resolved engine (`api` default for old rows),
  optional cli_version? not required. Existing model can be blank for native CLI
  default. Preserve model actually requested (do not guess model used).
- Env LLM_ENGINE=codex; LLM_ALLOW_API=false; CLI_ENABLED=true;
  CLI_TIMEOUT_SECONDS=120; CLI_RESERVE_TOKENS=8192; CODEX_CLI_PATH=,
  CLAUDE_CLI_PATH=, OPENCODE_CLI_PATH=; OPENCODE_MODEL= (must be explicit
  `openai/...` or another explicitly supported subscription provider).
- Root owns backend/api/cli_runtime.py and backend/api/test_cli_runtime.py ONLY.
  Backend integrator owns all other backend files.
- Runtime module functions:
  `engine_status(engine, refresh=False) -> dict`
  `list_engines(refresh=False) -> list[dict]` (CLI entries only)
  `run_cli(engine, prompt, model='', cancelled=None) -> (text, input_tokens|null, output_tokens|null)`
  `CliError` has safe Spanish string; no credential-bearing raw stdout/stderr.
- Status shape `{id,name,installed,authenticated:bool|null,available,auth_mode,
  detail,login_command,subscription_providers}`. No token values, account email or credential files.
  `available` means a qualifying local sign-in detected, not quota/model access
  verified. Only a successful execution verifies that particular inference.

## API additions

- GET `/api/engines/` -> `{default_engine,api_allowed,engines:[...]}`.
  Optional `?refresh=1` forces bounded cached status refresh.
- Agent serializer exposes engine and validates choices; PATCH can change it.
- Execution serializer includes engine. Integration list includes distinct CLI
  entries with above metadata; existing external integrations stay disconnected.
- API mode requires explicit LLM_ALLOW_API=true and key+model. No fallback.
- CLI enqueue does not require LLM_API_KEY or model (except OpenCode requires
  selected provider/model). Auth failure yields503 without fake message.
- Persist resolved engine/model at enqueue; worker dispatches only that engine.
- Preserve existing call_provider wrapper for previous test patches; dispatch
  inside it. Pass cancellation callback checking persisted execution state to
  run_cli. CLI error details safe and meaningful. No automatic retries.
- CLI reservation is conservative accounting, not a provider-enforced output
  token limit; time/process/output limits enforced. Native subscription quota
  and optional overage policies belong to the provider. Do not claim zero cost.

## Runtime constraints

shell=False, prompt via stdin (not shell text), isolated OS temporary directory
outside all project repositories (avoid inherited ancestor configuration),
credentials remain in native account store, API key and provider override env
removed from subprocess. Bounded timeout/output, process tree terminated on
cancel/timeout, no tool/permission bypass flags, no global config mutation.
Codex ignore-user-config/read-only + tools disabled; Claude restricted/tools
empty/strict empty MCP/no persistence/max-turns1 (not --bare: disables OAuth).
OpenCode pure + explicitly supported OAuth provider only + all permissions deny;
no reuse of Claude Pro tokens via OpenCode.

Tests mock CLIs except explicitly labelled manual live subscription smoke.
