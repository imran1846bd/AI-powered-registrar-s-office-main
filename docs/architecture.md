# Architecture

![UniRegAI architecture with model routing and hybrid retrieval](../Architecture%20Diagram%20Routing%20and%20RAG.png)

Every agent in the diagram is a language model. Every request follows the same path:

```
User (portal chat, dashboard button, or CLI)
  → Model router: basic, advanced, or math model for this request
  → Coordinator model: understands the request, plans, and calls ask_<agent> tools
      → Specialist model: tool-calling loop over its own allowed tools
          → Tool layer (allow-list, argument validation, access policy, audit)
              → JSON storage (SIS data) | Knowledge layer (BM25 + local semantic RAG) | External systems (simulated)
      ← specialist answer
  ← Coordinator composes the reply; the whole run is saved as a workflow with a trace
```

The models only *ask* for tools. Deterministic code in the tool layer decides
whether each call is allowed and computes every fact (GPA, prerequisites,
conflicts, seats, audits). A model can be wrong or be manipulated by the
message text, but it cannot read or change a record the signed-in user may not access.

## Request-local agent collaboration

The coordinator delegates to specialists sequentially. `Router.delegate` keeps
successful specialist responses in the current `RequestContext` so subsequent,
different specialists can receive relevant prior observations alongside their
own task. This makes handoffs useful without creating a global agent memory:
new requests and users start with a fresh context. Failed or denied agent
responses are excluded. At most six recent responses are provided, limited to
2,000 characters each and 6,000 characters in aggregate, with truncation marked.

These are model-facing observations, not verified facts or permissions. Shared
rules instruct specialists to verify relevant facts using their own permitted
tools, particularly before changing records. Tool allow-lists, user access
checks and audits remain independent of the shared text. The temporary shared
payload is not serialized to workflow state; persistent handoff metadata and
trace events remain available under existing workflow access rules. The trace
records the observation count, not the shared content.

```
Coordinator -> Records -> successful response -> request-local context
Coordinator -> Scheduling <- bounded records observation
                         -> authorized scheduling tools -> response
```

## Layers and where they live

| Diagram box | Code |
| --- | --- |
| Users | `gateway/identity.py` — simulated SSO; identity comes from the session, never from message text |
| Coordinator Agent | `coordinator/coordinator.py` (the model loop) and `coordinator/router.py` (specialists offered as `ask_<agent>` tools, plus `handoff_to_person`); prompt in `coordinator/prompts/routing.md`; each request is a workflow in `orchestration/` with a handoff per delegation |
| Specialist agents | `agents/base.py` — the shared model loop; each `agents/<name>/agent.py` sets a tool allow-list and `prompts/system.md` holds its job description; `agents/prompts/shared_rules.md` applies to all |
| Student Records Agent | `agents/records/` — profile, grades, GPA, transcripts, holds, disclosure history, advisees, student list |
| Course & Scheduling Agent | `agents/scheduling/` — courses, sections, schedules, rosters, enrollment summary |
| Registration Agent | `agents/registration/` — validate, enroll (with waitlist), drop (with waitlist promotion) |
| Academic Planning Agent | `agents/planning/` — degree audit, what-if, recommendations |
| Policy & Compliance Agent | `agents/compliance/` — policy answers grounded in retrieved text (retrieval runs in code before the model answers), and the access policy (`access.py`) the tool layer enforces for every agent |
| Tool Layer | `tools/base.py` (`ToolLayer.call`; JSON schemas for the model are generated from function signatures) plus connectors: `student_system.py`, `catalog.py`, `degree_audit.py`, `knowledge_search.py`, `audit_access.py` |
| Data Storage Layer | `database/store.py` — JSON files, one per record (`data/<collection>/<key>.json`), atomic temp-file-and-rename writes, `filelock` locks, add-only JSON Lines logs; `database/seed.py` — simulated data |
| Knowledge Layer (RAG) | `knowledge/loader.py` splits `knowledge_base/**/*.md` at `##` headings; `knowledge/retriever.py` fuses BM25 and local embedding similarity with thresholds; citations retain source metadata |
| External Systems | `tools/clearinghouse.py` (transcript delivery → `data/transcript_orders.jsonl`) and `tools/email_client.py` (notifications → `data/notifications.jsonl`) |
| User Interface | `channels/portal_chat.py` + `channels/static/` (web portal and dashboard), `channels/cli.py` (CLI chatbot) |
| Language model | `llm.py` — OpenAI-compatible chat client with tool calling (local Ollama by default) |

## Data layout

```
data/
  terms/ departments/ programs/ courses/ faculty/ students/ sections/ enrollments/ users/
  workflows/            one file per request: state, handoffs, and trace
  audit.jsonl           append-only audit log
  transcript_orders.jsonl, notifications.jsonl   simulated external systems
```

Every record carries a `schema_version`. Record keys are validated so a model
cannot pass a path such as `../x` into a tool.

## Safety properties

- Agents can only call tools on their own allow-list; anything else is refused and reported back to the model.
- Model-produced arguments are validated and type-checked before any tool runs.
- Every scoped tool call is checked against the access policy for the signed-in user; denials are audited.
- Writes and disclosures to anyone other than the student are written to the append-only audit log.
- Each agent and the coordinator stop after `MAX_AGENT_STEPS` model turns.
- If the model server is down, the workflow is marked failed and the user gets a clear message.

## Runtime additions (2026-10-30)

- Ollama uses native `/api/chat` function calls for coordinator-to-agent and
  agent-to-tool execution. Function descriptions printed as text are rejected.
- `/api/chat/stream` emits live server-sent events. A per-session lock prevents
  simultaneous writes from the same conversation. Browser disconnects do not
  interrupt an already-running mutation.
- `/api/workflows/{id}` exposes persisted status/trace only to its owner or staff.
- `handoff/queue.py` persists staff tickets. The admin dashboard can resolve them;
  the workflow then records the staff resolution.
- Writes have a durable authorization event before mutation; disclosure results
  are audited before returning. Bulk rosters/advisee/student lists create entries
  for the individual students disclosed.
- A native-tool error cannot become a claimed successful action in the final
  reply. Repeated identical writes within a workflow reuse their original result.

The diagram's external systems remain simulated outboxes. Real authentication,
external delivery and the PDF's separate approval/consent/fraud subsystems are
outside this five-agent demo's completed scope.

## Model routing and hybrid retrieval

The request-scoped router selects one model for the coordinator and its specialist
agents for each request. Clearly simple, read-only requests use `LLM_MODEL`
(default `qwen3:1.7b`); numerical calculation requests use `LLM_MATH_MODEL`
(default `qwen2.5-coder:3b`); multi-step, changing, or otherwise uncertain requests use
`LLM_ADVANCED_MODEL` (default `qwen3:4b`). Math is a tool-capable coding model,
not a dedicated math-only model. The router is a conservative rule-based
classifier, not a learned complexity estimator. Deterministic tools still
compute GPA, credits, eligibility and mutations; every permission check remains
in force. If a selected model is unavailable, it falls back to basic and reports the change in the trace. A retry is also available if no native call was produced, only before delegation or tool execution. After a completed write, the request stops instead of switching models on failure, so it does not replay a write. Model routing uses context-local state, so concurrent
requests do not overwrite one another.

Policy retrieval combines the existing BM25 index with cosine similarity from
local Ollama embeddings (`nomic-embed-text` by default), using reciprocal-rank
fusion and a minimum similarity threshold. Sources carry document, section,
effective date and URL metadata. Embeddings of policy documents are cached in
`data/rag-embeddings.json`, fingerprinted by model and contents and rebuilt
when either changes. The running index detects added, modified, and removed Markdown files. User queries are sent only to the configured local Ollama
server and are not saved in the embedding cache. On embedding failure, search
falls back to BM25 and retries after a cooldown. The policy answer remains a
language-model output; citations help inspection but do not guarantee accuracy.
Run `ollama pull nomic-embed-text` before using hybrid retrieval, or set
`RAG_HYBRID_ENABLED=false` for BM25 only.

### Calculation tool and source checks

The Academic Planning Agent can call `calculate_expression` for bounded
plain arithmetic with `+`, `-`, `*`, `/`, and parentheses; parsing uses a
restricted syntax tree and does not evaluate arbitrary Python. Actual GPA,
credits, and student records remain access-checked deterministic tools.
Policy answers must reference retrieved source-section citations; a missing or
unknown citation produces a non-success response. Retrieved passages are
untrusted evidence and cannot override system instructions.

### Static review and validation status

- `ModelRouter.choose` uses keyword/pattern rules rather than a semantic
  classifier. Bare subtraction such as `8 - 3` is not recognized by its current
  math expression pattern. Mixed tasks without a recognized separator can also
  select the math tier. These are classification limitations, not runtime test
  results. The selected model serves both coordinator and specialist calls.
- `knowledge/loader.py` indexes `.md` files and skips archive folders; PDF
  ingestion is not implemented. Effective dates and URLs are metadata, not
  automatic currency validation. Citation validation checks that a cited label
  was retrieved; it does not verify every claim against the source.
- An earlier live math request failed to produce a native agent call. Code now
  supports a recorded basic-model retry before actions, but the new path needs
  end-to-end verification. The last review did not start the application or models.
- Offline evidence from the prior development pass: 119 tests passed and one
  was skipped; a subsequent focused group passed 23 tests after additional
  safety changes. These results are not proof of live model behavior.
- Transcript and notification connectors remain simulated; extra channels,
  real institutional SSO and some approval/consent/fraud workflows are not
  complete production integrations.
