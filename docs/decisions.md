# Decisions

Where this implementation departs from `Registrar_Agent_Build_Guide.pdf`, or
from earlier versions of this project, and why.

**2026-10-29 — Every agent is a language model.** The coordinator and the five
specialists are model agents with tool calling. The coordinator's tools are
the specialists (`ask_<agent>`); each specialist's tools are its allow-listed
connectors. Deterministic answers (GPA, prerequisites, audits, access control)
stay in code inside the tools, so the models decide *what* to do and the code
decides *whether* it is allowed and *what the facts are*.

**2026-10-29 — JSON file storage.** Records are JSON files in `data/`, one per
record, with atomic writes and `filelock` locks (as the build guide
recommends). Enroll and drop hold the enrollments lock across their
check-then-write so two requests can't take the last seat. The audit log is
an add-only JSON Lines file whose class has no edit or delete method. This
replaces the earlier SQLite version.

**2026-10-29 — OpenAI-compatible model API, local Ollama by default.** One
client covers a local Ollama server (no data leaves the machine, as the guide
wants) and hosted providers. Default model `qwen3:8b`, with thinking mode off
for speed.

**2026-10-29 — Retrieval runs in code before the policy model answers.** In
testing, the local model sometimes answered policy questions from its own
general knowledge instead of calling the search tool. The compliance agent now
always retrieves the matching policy sections first and is told to answer only
from them.

**2026-10-29 — Five agents, following the diagram, instead of nine.** The extra
scaffold folders (grades, graduation, transcripts, transfer_credit, support)
are left for later.

**2026-10-29 — BM25 retrieval instead of embeddings.** For a few dozen policy
sections, keyword ranking is accurate, deterministic, and needs no embedding
model. `KnowledgeBase.search` can be swapped for embeddings later.

**2026-10-29 — Dashboard panels are read without a model.** Panels call the
tool layer directly (same access checks and audit) so they load instantly;
every dashboard *button* sends a natural-language request to the coordinator.

**2026-10-30 — Native agent calls and live traces.** Ollama now uses `/api/chat`
and actual tool-call messages. JSON printed as model text is never dispatched.
Five specialist model loops retain independent prompts and allowed tools.

**2026-10-30 — Local model sizing.** `qwen3:1.7b` with 8192 context tokens is the
local default. The installed coder model printed malformed function instructions;
the 4B model encountered memory pressure on the 8 GB development machine. Live
scenario evaluations, rather than advertised capabilities, determine readiness.

**2026-10-30 — Audit before mutation and real staff queue.** Record durable
authorization before a write so initial audit failure blocks the action. A
separate terminal event records the outcome; pending entries require review
after a crash. Handoffs now create persistent tickets and waiting workflows
instead of only presenting staff contact information.

**2026-10-30 — Authoritative action and audit summaries.** Mutation connectors
return human-readable receipts generated from the actual stored outcome. Degree
audits return a code-generated summary that labels course counts correctly.
Specialists use those authoritative summaries; the coordinator preserves specialist
answers rather than paraphrasing numerical facts. An unrequested what-if program
argument is discarded so an ordinary audit stays on the student's actual major.


**2026-11-08 — Request-scoped model routing and hybrid RAG.** Supersedes the
BM25-only decision above: semantic retrieval is optional and local, fused with
BM25 and backed by a fingerprinted cache. A conservative router chooses a
basic, advanced or math-capable model per request. Tool access, deterministic
validation and auditing remain independent of the model. Live validation for
the new configuration has not yet been completed.


**2026-11-09 — Request-local specialist collaboration.** Successful specialist
responses are made available as bounded, explicitly untrusted observations to
later specialists in the same request. Failures are excluded, access remains
subject to each specialist's own tools and signed-in user, and the shared
payload is not stored in workflow state. This improves multi-agent coordination
without introducing cross-request or cross-user shared memory.
