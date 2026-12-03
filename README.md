# AI-powered-registrar-s-office-main

**Project:** UniRegAI — AI-powered Registrar's Office

**Maintainer:** Imran

UniRegAI is a local multi-agent university registrar application for students,
faculty and registrar staff. A coordinator language model delegates requests to
five specialist agents, which retrieve records, validate registration, calculate
academic progress and answer policy questions through permission-checked tools.

The project includes a university-style web portal, password login, role-specific
dashboards, streaming chat, academic reports and a persistent staff handoff queue.
All seeded records are fictional: **12 students, 8 faculty members, 35 courses and
3 degree programs** (Computer Science, Mathematics and Physics).

## Answer quality and graduation advice

Questions and follow-ups receive a direct explanation; the full formatted audit
is used for report requests. Specialists receive the original question and a
bounded copy of recent conversation, and recheck current records through their
authorized tools.

Personal graduation checks now combine the major audit with earned/projected
credits toward 120, cumulative GPA, and general-education verification. A major
that is fully scheduled does not establish graduation eligibility. Roadmaps use
the conflict-checked advising proposal and distinguish suggestions from actual
enrollment; unknown future course offerings do not establish a graduation date.

“What if I fail Probability?” uses a read-only failure simulation to check the
specific course, required versus elective status, replacement options, and the
projected credit gap. It never changes a grade or registration. Waitlisted
courses do not count as in-progress or projected completion.

Filtered faculty/staff questions use the requested program, advisor and term
instead of silently returning an unfiltered report. Provider fallback also
keeps a working basic API available when only an advanced tier is unavailable.

## Model routing and improved policy search

UniRegAI routes each request to a basic, advanced or math tier. Model names
and providers are configurable in `.env`. The bundled `.env.example` configures
hosted API tiers and a local fallback; the `--local` launcher instead uses
`qwen3:1.7b` for all tiers unless `LOCAL_MODEL` is set in the shell. Without a
configuration file, the built-in settings use local `qwen3:8b`. Python tools
perform academic calculations and check access independently of model text.
Routing decisions appear in the workflow trace.

### Local, hosted API, or both

Every tier can run on a local Ollama model or on a hosted API:

- **Local only**: start with `scripts/start.py serve --local` and Ollama.
- **Hosted only**: point `LLM_BASE_URL` at `https://api.openai.com/v1`, set the
  three model names (for example `gpt-6.2-sol`) and `OPENAI_API_KEY`. The app
  then uses the Responses API, like `client.responses.create(model=..., input=...)`,
  with native function calling and `store: false`.
- **Hybrid**: keep the basic tier local and set `LLM_ADVANCED_BASE_URL` (and
  optionally `LLM_MATH_BASE_URL`) to the API. If the API is down or
  rate-limited before any record change, the request falls back to the local
  model automatically.

Other OpenAI-compatible servers use Chat Completions; `LLM_API_STYLE` can force
`responses` or `chat`. Policy embeddings stay local when the basic tier is
Ollama. Note that a hosted tier sends student records in its prompts to that
provider, so check your FERPA/data agreement before using one with real data.

### Response time

Each chat request runs in sequence: the coordinator picks a specialist, the
specialist alternates model calls and tool calls, and the coordinator then
decides whether more work is needed. These controls keep that chain short:

- **Thinking only where it helps.** See the two reasoning settings above.
- **Early finish for single-task messages.** When a message has no joining words
  or punctuation (such as "and", "then", "also", a comma, or two questions) and
  every specialist succeeded, the answer is returned without another coordinator
  call. Multi-part messages still go back to the coordinator, so dependent steps
  ("add MATH 210 then show my schedule") keep their order.
- **No repeat of an identical model.** The fallback to the basic model is
  skipped when the basic model has the same name and thinking setting as the
  model that just failed, since a deterministic retry would only double the wait.
- **Step limit.** `MAX_AGENT_STEPS` caps model/tool rounds for the coordinator and
  for each specialist; the recommended value is `4`.
- **Optional routing model.** `LLM_COORDINATOR_MODEL` can give the coordinator's
  routing step its own model with thinking off; if that model makes no agent call
  or is unavailable, the request's own model takes over. It is off by default. In
  a 12-message routing check, `qwen3:8b` with thinking off chose the right
  specialist 12/12 times at about 1.3 s per call, while `qwen3:4b` scored 8/12 at
  about 20 s, so a smaller routing model is not recommended with these models.

- **Parallel specialists.** When the coordinator asks several specialists in
  one turn ("my GPA and my schedule"), they run at the same time. Messages that
  change records (add, drop, enroll, order...) keep the specialists in order,
  so a later step sees the earlier change.
- **Parallel lookups.** When a specialist asks for several read-only tools in
  one turn, they run at the same time. Any write keeps that turn sequential.
- **Models stay loaded.** Ollama keeps models in memory for `LLM_KEEP_ALIVE`
  (default `30m`), and the server loads the models and policy embeddings in
  the background at startup, so the first message does not wait for a load.
- **Faster audit log.** Appending to `data/*.jsonl` no longer re-reads the
  whole log, and the live workflow trace is saved at most twice a second.

For parallel model calls to actually overlap, Ollama must serve more than one
request at a time (`OLLAMA_NUM_PARALLEL=2 ollama serve`). **On an 8 GB Mac keep
it at 1**: each slot adds its own context memory, and in testing two slots
pushed `qwen3:4b` to 5.5 GB, partly onto the CPU, with the Mac swapping (model
load took over 5 minutes instead of about 1). The app-side parallel work
still helps with one slot.

Model choice on 8 GB: the `qwen3:4b` tag now installs the thinking-only
Qwen3-4B-Thinking-2507, which cannot turn thinking off; its reasoning is slow
and leaks into answers. Use `qwen3:1.7b` (thinking can be turned off), or a
non-thinking 4B build such as `qwen3:4b-instruct-2507`. `MAX_PARALLEL_TASKS` (default `4`) caps how many
specialists or lookups the app runs at once. Using one model for every tier
also avoids Ollama swapping models in and out of memory between steps.

Small models often skip a native agent call or invent facts. So: when the
coordinator will not delegate, specialists are chosen by keyword
(`coordinator/keyword_routes.py`); a student's own GPA, credits, standing and
holds come straight from their record; faculty/staff risk and graduation
reports are built in code; and a specialist that has looked nothing up may only
ask a clarifying question, never state a fact.

Answers instead of refusals: a policy answer that forgets the citation format
is kept and its sources are attached; a specialist that runs out of steps
answers from the facts it already gathered; and a general question that no
specialist handles is answered directly after one routing attempt.

Policy search combines BM25 and local semantic embeddings with source and
section citations. For the default `--local` setup, install:

```bash
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
```

If you override a tier in `.env` with a different model, pull that model too.

The first policy search builds a local document embedding cache and may take
longer. If embeddings are unavailable, the system falls back to BM25; set
`RAG_HYBRID_ENABLED=false` to use BM25 alone. The model router is rule-based,
so ambiguous requests select the advanced model. On limited RAM, model
loading may be slow; an unavailable selected model can fall back to basic and is
shown in the trace. Following a completed write, a model failure stops the
workflow instead of switching models and potentially replaying an action. This project uses fictional records and results should be
checked against the cited policy.

### Review status and known limits

- The request classifier uses explicit rules, not a learned complexity model.
  Ambiguous or multilingual inputs can still be misclassified. Routing and
  fallback decisions appear in the workflow trace.
- The knowledge loader indexes local Markdown files only. Uploading or placing a
  PDF in `knowledge_base/` does not currently make the PDF searchable. Source
  and effective-date metadata are returned, but a citation match is not a
  factual-entailment check or a guarantee that a policy is currently applicable.
- The tool layer, coordinator, five specialists and dashboard are present in
  code. Transcript/notification connectors are local simulations, and some
  extra channels and approval-related modules are placeholders.
- The answer-quality repair is covered by 228 passing offline tests (one
  live-only test skipped), plus live hosted-model checks of the existing 13
  scenarios and the three screenshot questions. Live scenario assertions check
  relevant tools, graduation facts, explanation style and read-only behavior;
  they are regression checks, not a guarantee that every generated answer is
  correct. Local Ollama inference was not validated in this repair because the
  local server was unavailable; policy retrieval used its BM25 fallback.


![Updated model routing and RAG architecture](Architecture%20Diagram%20Routing%20and%20RAG.png)

## Features

| Area | Implemented functionality |
| --- | --- |
| Student records | Profiles, grades, GPA, schedules and transcript requests |
| Courses and scheduling | Course catalog, sections, faculty teaching schedules and rosters |
| Registration | Enrollment, add/drop, waitlists, prerequisites, holds, timetable conflicts and credit-limit checks |
| Academic planning | Degree audits, major-change what-if analysis and next-term course recommendations |
| Academic reports | Course/professor grade distributions, graduation readiness and academic-risk cohorts |
| Advisor planning | Assigned-advisee course plans with prerequisite, seat, hold, conflict and combined-credit checks |
| Policy and compliance | Policy retrieval, access enforcement and audited record disclosures |
| Portal | University ID/password login, student/faculty/staff dashboards and report filters |
| Agent visibility | Streamed coordinator, specialist and tool events with an expandable execution trace |
| Staff follow-up | Durable handoff tickets, workflow status and administrator resolution |

## Degree programs

Three fictional B.S. programs are seeded in `data/programs/`. Degree audits,
major-change what-if analysis, course recommendations and graduation reports
all check students against these requirement lists.

| Code | Program | Core courses | Cognates | Electives |
| --- | --- | --- | --- | --- |
| `BS-CS` | B.S. Computer Science | CS 101, 102, 201, 210, 220, 301, 450 | MATH 151, 152, 210, 220 | 2 of CS 310, 320, 330, 340, 410 |
| `BS-MATH` | B.S. Mathematics | MATH 151, 152, 210, 220, 251, 280, 320, 330 | CS 101, PHYS 171 | 2 of MATH 310, 340, 410, 420 |
| `BS-PHYS` | B.S. Physics | PHYS 171, 172, 271, 280, 310, 320, 330, 340, 450 | MATH 151, 152, 220, 251, 280; CS 101 | 1 of PHYS 350, 410 |

To add a program, place another JSON file in the same format in
`data/programs/` and add any new courses it references to `data/courses/`. The
program list is read from these files, so no code change is needed.

## Architecture

```mermaid
flowchart TD
    Users[Students · Faculty · Registrar staff] --> Portal[Web portal / CLI]
    Portal --> ModelRouter[Model Router: basic / advanced / math]
    ModelRouter --> Coordinator[Coordinator model]
    Coordinator --> Records[Student Records Agent]
    Coordinator --> Scheduling[Course & Scheduling Agent]
    Coordinator --> Registration[Registration Agent]
    Coordinator --> Planning[Academic Planning Agent]
    Coordinator --> Compliance[Policy & Compliance Agent]
    Records & Scheduling & Registration & Planning & Compliance --> Tools[Permission-checked Python tools]
    Tools --> Store[JSON record storage]
    Tools --> Knowledge[Hybrid policy retrieval: BM25 + local embeddings]
    Tools --> External[Simulated transcript / notification services]
    Tools --> Audit[Audit log and workflow records]
```

The coordinator invokes specialists through native model tool calls. Each
specialist has its own prompt, tool allow-list and model/tool loop. A request can
use several specialists, with dependent work executed in sequence. Python tools
calculate GPA, degree progress and registration eligibility; model text does not
override those calculations or access rules.

### Sharing information between agents

The coordinator can call multiple specialists in sequence. When a specialist
finishes successfully, its response becomes an observation available to later,
different specialists in the **same request**. For example, a scheduling agent
can see an earlier records agent response while handling the student's request.
This is coordinator-mediated, request-local sharing, not a shared cross-user store.

The handoff includes at most six recent responses, with up to 2,000 characters
per response and 6,000 characters in total; truncated excerpts are marked.
Failed and denied responses are excluded. The temporary sharing payload is not
saved in workflow state, although normal workflow handoff metadata and traces
are persisted. Agent responses may be incomplete, stale or model-generated:
specialists are instructed to treat them as untrusted and verify relevant facts
with their own permission-checked tools, especially before a write. Existing
access checks and tool allow-lists remain enforced. A trace event records the
number of shared observations, rather than their contents.

For local Ollama, the runtime uses `/api/chat` and `message.tool_calls`. Printed
JSON pretending to be a tool call is rejected. JSON remains the record and API
format. For advisee-group requests, the planning agent exposes cohort tools to
reduce invented single-student IDs; the model still chooses and invokes tools.

## Requirements

- Python **3.12 or newer**.
- `uv`, or a Python virtual environment with `pip`.
- A running Ollama server with a model that supports native tool calling.

The local-mode launcher uses `qwen3:1.7b`, and policy search uses
`nomic-embed-text`. Model memory needs depend on the selected model and context.
No frontend build step is needed: FastAPI serves the HTML, CSS and JavaScript directly.

## Run the project: complete setup guide

Follow these steps in order. Commands run on your own computer; GitHub stores the
source code and does not run the portal. The repository name used in this guide
is `AI-powered-registrar-s-office-main`.

### 1. Prepare the required programs

Install Python 3.12 or newer, Git, and Ollama using their official installers.
Open a new Terminal (macOS/Linux) or PowerShell (Windows) after installation.
Check that the commands are available:

macOS/Linux:

```bash
python3 --version
git --version
ollama --version
```

Windows PowerShell:

```powershell
py --version
git --version
ollama --version
```

The Python version must be at least 3.12. If several Python versions are installed,
use a supported one when creating the virtual environment below.

### 2. Download the repository

Clone Imran’s repository:

```bash
git clone https://github.com/imran1846bd/AI-powered-registrar-s-office-main.git
cd AI-powered-registrar-s-office-main
```

Alternatively, choose **Code → Download ZIP** on the repository page, extract
it, and open a terminal inside the extracted folder. The project root is the
folder containing `README.md`, `pyproject.toml`, `src/` and `scripts/`.

If you already have this project's folder on your computer, open that folder
instead of downloading another copy. For example, if your project folder is named
`AI-powered-registrar-s-office-main` on the Desktop:

```bash
cd ~/Desktop/AI-powered-registrar-s-office-main
```

Run all subsequent project commands from this folder.

### 3. Start Ollama and download the models

Open the Ollama application. If it is not already running as a background service,
start it in a separate terminal:

```bash
ollama serve
```

Keep that terminal open. In another terminal, download the default chat model and
the policy-search embedding model, then check they are installed:

```bash
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
ollama list
```

Confirm that both models appear in the list. If you configure a different model
for any tier in step 5, pull that model as well. Downloading needs Internet access and
is normally required only once. If `ollama serve` reports that port 11434 is already
in use, Ollama may already be running; check with `ollama list` before starting a
second server.

### 4. Install the Python dependencies

Choose **one** installation method. The virtual-environment method does not need
`uv` and does not require activating the environment.

**macOS/Linux — Python virtual environment:**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e . pytest httpx
```

**Windows PowerShell — Python virtual environment:**

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e . pytest httpx
```

**Alternative, if `uv` is already installed (all platforms):**

```bash
uv sync
```

Dependencies are declared in `pyproject.toml`; the `uv` workflow also uses
`uv.lock`. The frontend is served directly: no Node.js, npm install or frontend
build is required to run the portal.

### 5. Configure the environment

Copy the example once and choose your preferred mode. The example configures a
hosted API and requires your own API key. To run entirely on Ollama without an
API key, use the `--local` start command in step 6. Preserve an existing `.env`
when restarting an already configured project.

macOS/Linux:

```bash
[ -f .env ] || cp .env.example .env
```

Windows PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

The example configures hosted API tiers. Set your own `OPENAI_API_KEY` in
`.env` only if you plan to use them. For Ollama without an API, use `--local`
in step 6. The launcher defaults to `qwen3:1.7b`, uses it for all tiers and
disables hosted API calls. To choose another installed Ollama model, set
`LOCAL_MODEL` as an environment variable **before starting the launcher**:

```bash
LOCAL_MODEL=qwen3:8b .venv/bin/python scripts/start.py serve --local
```

In PowerShell use `$env:LOCAL_MODEL="qwen3:8b"` before starting the portal.
Pull the selected model with `ollama pull` first. Do not put API keys in the
README or commit `.env`. Restart the portal after changing configuration.

Explicit environment variables take precedence over `.env`. Some Linux shells
set `HOST` to the machine's name, which makes the portal listen on the network
address instead of `127.0.0.1`. Check with `echo $HOST`; if it is set, start the
portal with `HOST=127.0.0.1` in front of the command in step 6.

### 6. Start the portal

For local Ollama mode, first run `ollama pull qwen3:1.7b` and
`ollama pull nomic-embed-text`. Use the command matching your installation:

macOS/Linux:

```bash
.venv/bin/python scripts/start.py serve --local
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts/start.py serve --local
```

With `uv`:

```bash
uv run python scripts/start.py serve --local
```

To use the hosted models configured in `.env` instead, omit `--local` and
provide your own API key. Hosted providers can receive information supplied in
prompts; use only data you are authorized to send.

Wait for the log to report `Portal running at http://127.0.0.1:8000`. Keep this
terminal open while using the application. Startup checks the model server and
seeds missing data files with fictional academic records.

The launcher adds `src/` to Python's import path. This also avoids a macOS
editable-install issue when a downloaded `.pth` file has a hidden filesystem flag.

### 7. Open the browser and log in

Open **http://127.0.0.1:8000/** in a browser on the same computer. `127.0.0.1`
refers to the computer where the browser is running; it is not a public website.

If the portal runs on a remote machine (for example over SSH or VS Code Remote),
forward the port instead of opening the server's network address, which a
firewall may block. In VS Code, open the **Ports** panel, choose **Forward a
Port**, enter `8000` (or `<server-address>:8000` if the log shows a non-local
address), then open the forwarded `localhost` address. With plain SSH, use
`ssh -L 8000:127.0.0.1:8000 <server>` and open http://127.0.0.1:8000/ locally.

After the first portal startup, open `data/demo-credentials.md` in a text editor.
It lists each account's role, name, university ID and password. For a convenient
root-level `CREDENTIALS.md` copy, run the following in a second project terminal:

macOS/Linux:

```bash
.venv/bin/python scripts/export_credentials.py
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts/export_credentials.py
```

With `uv`:

```bash
uv run python scripts/export_credentials.py
```

Enter the university ID and its password on the login page. Example IDs:

- `S1001`: student dashboard, own records and degree progress.
- `F2001`: faculty dashboard, teaching sections and assigned advisees.
- `A9001`: registrar dashboard, academic reports and staff handoff queue.

A fresh installation generates new random passwords. The published credentials
later in this README belong to the original local demo; your generated sheet is
the source of truth for your installation.

### 8. Confirm the application works

1. Log in as a student and check the overview, schedule and degree progress.
2. Open **Ask UniRegAI** and send “Show my grades and schedule.”
3. Watch coordinator/agent/tool events while Ollama processes the request.
4. Expand the execution trace and look for specialist handoffs. If multiple
   different specialists finish in sequence, a `shared_context` event records
   how many earlier successful observations were made available; the trace does
   not expose their contents. The model decides which specialists to call, so
   the event is not guaranteed for every question.
5. Switch to faculty or registrar login and open **Academic reports**.
6. Try a term/program filter and select **Update report**.

Chat may take longer than dashboard loading because it performs local model
inference. Keep Ollama and the portal running until the response finishes.

### 9. Stop and restart later

Press **Ctrl+C** in the portal terminal to stop it. If you started Ollama with
`ollama serve` in another terminal, Ctrl+C there stops that server too.

For later use, start Ollama, open the project folder and run the same portal
command from step 6. Existing records and passwords persist. You do not need to
reinstall dependencies, download the model again, or run `seed` on every launch.

If port 8000 is occupied, choose another port:

```bash
# macOS/Linux
.venv/bin/python scripts/start.py serve --local --port 8001
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe scripts/start.py serve --local --port 8001
```

Then open **http://127.0.0.1:8001/**. With `uv`, use
`uv run python scripts/start.py serve --local --port 8001`.

## Login and demo accounts

Enter a university ID and password on the login page. The server assigns the role;
users do not select their own role or pick an account from a public list.

The first portal startup provisions unique demo passwords once. The private sheet
is stored in `data/demo-credentials.md`. Export a convenient root-level copy with:

```bash
.venv/bin/python scripts/export_credentials.py
```

This creates `CREDENTIALS.md`, which is ignored by Git. The current local demo
credentials are also listed below for convenient testing. Authentication uses salted PBKDF2 hashes in
`data/auth/`; existing passwords persist across restarts. Login attempts are
rate-limited and sessions expire after eight hours. These accounts are local demo
identities, not a connection to university SSO.

| Role | Example university ID | Dashboard access |
| --- | --- | --- |
| Student | `S1001` | Own records, schedule, degree progress and proposed course plan |
| Faculty | `F2001` | Own teaching sections, rosters and assigned advisees/reports |
| Registrar staff | `A9001` | Registrar-wide records, reports, audit information and handoff queue |

### Current local demo credentials

Use these accounts with the existing local demo at http://127.0.0.1:8000/.
These passwords are published for fictional demo accounts. A fresh checkout
provisions new random passwords, so use its own `data/demo-credentials.md` if
these credentials do not match. This table does not configure or reset passwords.
Do not reuse these published passwords for real accounts or an Internet-facing deployment.

| Role | Name | Username | Password |
| --- | --- | --- | --- |
| admin | Jordan Avery (Registrar) | `A9001` | `u1Ddcm_2FWiev7SnSduH` |
| faculty | Dr. Grace Liu | `F2001` | `ia1PKwGmgADeE2ZY9MYn` |
| faculty | Dr. Alan Okafor | `F2002` | `2FSgzRD7-LPakAlCVWAG` |
| faculty | Dr. Priya Raman | `F2003` | `AQ5zxD4keQyfKGblmX_M` |
| faculty | Dr. Helena Novak | `F2004` | `EuBEZG7ylWgc5qAYHG3F` |
| faculty | Dr. Marcus Bell | `F2005` | `ejywEuSaCeC_H0CLpjc-` |
| faculty | Dr. Ruth Adeyemi | `F2006` | `gU6teJkFqIqfdC4AluiS` |
| faculty | Dr. Lise Tanaka | `F2007` | `m6t_zC67WLpNK4HvMVdW` |
| faculty | Dr. Omar Farouk | `F2008` | `ZYAApxOy65HsUdElirOO` |
| student | Ava Martinez | `S1001` | `JYwFHUZDTQOXWVTo_GIk` |
| student | Ben Okoro | `S1002` | `CHRL5njLaOftaX3E9cJj` |
| student | Chloe Nguyen | `S1003` | `jjfeJ_B3eYM-XmM7kqdI` |
| student | Diego Ramirez | `S1004` | `CmSgUDnxLkYq7IFzQbq9` |
| student | Elena Petrova | `S1005` | `6UyWldrH39PiwedMyoaf` |
| student | Farah Siddiqui | `S1006` | `-3o__pMNkgDgwbyVTEGt` |
| student | George Lindqvist | `S1007` | `oVNP7Q4XY5-1uQOCT7qc` |
| student | Hana Kim | `S1008` | `xiGAg7si4gP9A2GzseS5` |
| student | Isaac Mensah | `S1009` | `480NP81liPtiDSurKLhx` |
| student | Julia Costa | `S1010` | `1T7LUyP0q8_8DUFoq19z` |
| student | Kenji Watanabe | `S1011` | `oi_YTvVAnNCAF_2C_Emm` |
| student | Leila Haddad | `S1012` | `T-vT2Boqn7rSL2xX4BZ9` |

The CLI provides a development identity selector instead of the portal login:

```bash
.venv/bin/python scripts/start.py chat --user S1001 --trace
```

## Chat workspace

Open **Ask UniRegAI** to use the full conversational workspace. The input supports
Enter to send and Shift+Enter for a new line. Suggested questions start a request;
**New chat** clears the active session context while preserving saved workflow and
audit records. Session messages reappear after a page refresh while the login
session remains active.

## Example requests

| Signed-in role | Request |
| --- | --- |
| Student | “Show my grades and schedule.” |
| Student | “Run my degree audit.” |
| Student | “What if I switched to Mathematics?” |
| Student | “Can I take CS 450 next term?” |
| Student | “How is GPA calculated?” |
| Faculty | “Show my advisees.” |
| Faculty | “Show my course grade statistics for SP2026.” |
| Faculty | “Create course plans for my advisees for SP2027.” |
| Registrar staff | “Show grade statistics for CS in SP2026.” |
| Registrar staff | “Graduation readiness report for all students.” |
| Registrar staff | “Academic risk and probation report for all students.” |
| Registrar staff | “Show the audit log.” |

Enrollment requests perform actual changes to the local fictional records.
Course advice and advisor plans only propose courses; they do not enroll anyone.

## Academic reports

Choose **Academic reports** in the faculty or registrar dashboard. Grade reports
filter by term, department and course. Graduation/risk reports filter by term and
program. Faculty scope is enforced on the server for taught sections and assigned
advisees; students cannot access cohort reports.

- **Grade distribution:** exact grades, A/B/C/D families, credit-weighted GPA,
  F rate and pending results. Each completed attempt counts, including repeats.
  Withdrawals and non-GPA grades are excluded from A–F calculations.
- **Graduation readiness:** checks 120 earned credits, cumulative GPA ≥ 2.0 and
  major course requirements. Projections assume passing enrolled courses and
  exclude waitlists. Missing general-education verification stays explicit.
  Applications and final staff approval still require review; the report does
  not confer degrees.
- **Academic risk:** applies the recorded cumulative GPA < 2.0 probation threshold.
  Recent-term watch and repeated-low-term priority flags are advising indicators.
  No institutional dismissal rule is recorded, so dismissal remains undetermined.
- **Advisor plans:** checks prerequisites, holds, seats, existing enrollment,
  pairwise conflicts and the combined credit limit before proposing unmet
  requirements. Blocked courses are shown for follow-up.

These calculations are available to agents through native tools and to the
portal through authenticated report endpoints.

## Configuration

Settings are read from environment variables and `.env`; explicit environment
variables take precedence. See `.env.example` for the complete template.

| Setting | Default | Purpose |
| --- | --- | --- |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | Model provider; local Ollama is detected by the runtime |
| `LLM_MODEL` | `qwen3:8b` | Basic model for simple requests |
| `LLM_ADVANCED_MODEL` | `qwen3:8b` | Model for complex, multi-step or changing requests |
| `LLM_MATH_MODEL` | `qwen3:8b` | Tool-capable model for calculation requests |
| `RAG_EMBEDDING_MODEL` | `nomic-embed-text` | Local policy-document embedding model |
| `RAG_HYBRID_ENABLED` | `true` | Combine lexical and local semantic retrieval |
| `LLM_API_KEY` | Empty | Optional hosted-provider credential |
| `LLM_REASONING_EFFORT` | `medium` | Qwen3 thinking for the basic and advanced tiers; `none` (recommended) for faster replies |
| `LLM_MATH_REASONING_EFFORT` | Same as `LLM_REASONING_EFFORT` | Qwen3 thinking for the math tier only |
| `LLM_COORDINATOR_MODEL` | Empty | Optional separate non-thinking model for the coordinator's routing step; empty uses the request's model |
| `LLM_TIMEOUT` | `120` | Timeout in seconds for each model response |
| `MAX_AGENT_STEPS` | `8` | Maximum model/tool rounds for the coordinator and each specialist; `4` recommended |
| `LLM_NUM_CTX` | `8192` | Ollama context budget |
| `LLM_NUM_PREDICT` | `1024` | Ollama output budget |
| `CURRENT_TERM` | `FA2026` | Term currently in progress |
| `REGISTRATION_TERM` | `SP2027` | Term open for registration |
| `MAX_CREDITS` | `18` | Default registration credit cap |
| `DATA_DIR` | `data` | Local record storage |
| `KNOWLEDGE_BASE_DIR` | `knowledge_base` | Policy/catalog source documents |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Portal address |

An existing `.env` may override these defaults. If local inference times out,
raise `LLM_TIMEOUT`, for example to `180`. Response time depends on available RAM
or GPU load, the thinking settings, and how many model/tool turns the request
needs (see [Response time](#response-time)).

Hosted OpenAI-compatible tool-calling providers can be configured with
`LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`. Clear `LLM_REASONING_EFFORT` if the
provider does not support it. Hosted configuration sends model requests to that
provider; local Ollama inference stays on the configured local server.

## API overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/login` | Verify university ID and password |
| POST | `/api/logout` | End the current session |
| GET | `/api/me` | Read signed-in identity |
| GET | `/api/dashboard` | Load the role-specific dashboard |
| GET | `/api/chat/history` | Restore the signed-in session’s visible conversation |
| POST | `/api/chat/reset` | Clear the session’s conversation context without deleting saved workflows |
| POST | `/api/chat` | Run a chat request |
| POST | `/api/chat/stream` | Stream execution events and the final response |
| GET | `/api/analytics/{report}` | Read `grades`, `graduation`, `risk` or `advising` reports |
| GET | `/api/workflows/{workflow_id}` | Read an accessible workflow |
| POST | `/api/handoffs/{ticket_id}/resolve` | Resolve a staff ticket as an administrator |

Dashboard, chat, workflow and report endpoints require authentication. The tool
layer applies additional role and record-level checks. There is no public
`/api/users` directory endpoint.

## Testing

```bash
# Offline unit/integration tests; scripted models, no Ollama required.
.venv/bin/python -m pytest -q

# Enable the live-model pytest check.
RUN_LIVE_LLM=1 .venv/bin/python -m pytest -q -k live

# Full native Ollama evaluation suite.
PYTHONPATH=src .venv/bin/python scripts/run_evals.py

# Run one scenario and save its results.
PYTHONPATH=src .venv/bin/python scripts/run_evals.py \
  --case advisor-plans --output advisor-eval.json
```

A previous pre-routing development baseline recorded **98 tests passed, 1 skipped**; its **13/13 live scenarios** used only `qwen3:1.7b`. The new multi-model routing and hybrid retrieval need their own live evaluation. Live
evaluations cover the five specialists, enrollment, multi-agent delegation,
privacy, handoff and academic reports. They use temporary fictional data and
leave portal records unchanged. Failed scenarios return a nonzero exit status.

## Project structure

```text
src/registrar_agent/
├── coordinator/       # Model-driven specialist delegation
├── agents/            # Five specialists, shared loop and agent prompts
├── tools/             # Permissions, academic calculations and operations
├── database/          # JSON storage and fictional seed data
├── gateway/           # Identity, password authentication and sessions
├── knowledge/         # Document loading, lexical and local semantic retrieval
├── audit/             # Record-disclosure and operation audit logging
├── orchestration/     # Workflows and staff handoffs
├── channels/          # FastAPI portal, static dashboard and CLI
├── config/            # Environment-backed settings
└── llm.py             # Ollama / compatible-provider model client
knowledge_base/        # Policies, catalog, calendar, forms and FAQs
scripts/               # Startup, credential export and live evaluations
tests/                 # Unit and integration tests
docs/                  # Architecture and implementation decisions
data/                  # Generated local records and private authentication data
```

Further documentation: [Architecture](docs/architecture.md),
[Decisions](docs/decisions.md) and [Task inventory](docs/task_inventory.md).

## Persistence and current boundaries

Writes require an authorization audit entry before the operation; audit preflight
failure blocks the write. Follow-up events record success or failure. Repeated
completed writes are deduplicated within a workflow. JSON files do not provide a
transaction spanning several files, so an interrupted operation may require
reconciliation. The handoff queue and transcript/notification integrations are
local simulations rather than real external services.

Policy retrieval combines BM25 with local Ollama semantic embeddings over Markdown documents when enabled; BM25 remains the fallback. Extra scaffold
modules for channels, approvals and additional agents are placeholders. The portal
uses fictional local identities and is a demonstration, not a production student
information system or official university service.

To deliberately reset seeded records, first preserve any local work, then run:

```bash
.venv/bin/python scripts/start.py seed
```

This overwrites the seeded academic records. It is not needed for normal startup.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Model unavailable at startup | Start Ollama and confirm `ollama list` includes the configured model |
| Inference is slow or times out | Set `LLM_REASONING_EFFORT=none` (thinking is on without a `.env`), then check RAM/GPU load, model size, `MAX_AGENT_STEPS` and `LLM_TIMEOUT` |
| Portal link does not open from another computer | Forward the port (see step 7); also check whether a shell `HOST` variable changed the listen address |
| `registrar_agent` cannot be imported | Run from the project root using `scripts/start.py` |
| Port 8000 is occupied | Use `serve --port 8001`, or stop the existing portal |
| Login credentials are unknown | Read the private credential sheet or run `scripts/export_credentials.py`; stored hashes cannot recover a missing original sheet |
| A report shows no rows | Check the selected term/program/course and the signed-in user's scope |

## License

See [LICENSE](LICENSE).
