# Repo 4 - IAT Service SDK

Expose the completed IT support agent as an API and use the supplied simple
frontend. Repair **three marked service integration fields**. Completed
ingestion, retrieval, the native IAT agent and all four tools are included.

## 1. Reuse the shared environment and workshop database

Open this folder in VS Code. **Ctrl+Shift+P -> Python: Select Interpreter**:
choose the same Python 3.12 environment used for Repos 1-3. Activate it in
each terminal too; interpreter selection may not activate an existing terminal.
There is no `.venv` or credential file in this repository.

```powershell
Set-Location "$env:USERPROFILE\Desktop\IT_SUPPORT_REPO4"
# Adjust this activation path to the shared environment you actually created.
& "$env:USERPROFILE\Desktop\IAT_Workshop\.venv\Scripts\Activate.ps1"
python -m pip check
```

The baseline is Agent 2.6.3, Ingestion 3.0.6, Retrieval 1.1.22 and Service
1.1.26. `requirements.txt` is supplied for environment recovery, not another
exercise. If needed, install it in that shared environment with internal
package-registry access:

```powershell
python -m pip install --index-url "https://artifactory.oci.oraclecorp.com/api/pypi/global-release-pypi/simple" -r .\requirements.txt
```

Keep the prepared `qwen3:4b` model/template and supplied generation settings.
Ollama must also have `qwen3-embedding:0.6b`. The Oracle schema is the existing
**IT_SUPPORT_WORKSHOP** in **FREEPDB1**, with 16 chunks and 1024-dimensional
vectors. Do not use or reset the main application's database user.

In the terminal that will start the server:

```powershell
$env:IAT_IT_USER = "IT_SUPPORT_WORKSHOP"
$env:IAT_IT_DSN = "localhost:1521/FREEPDB1"
$secret = Read-Host "Workshop Oracle password" -AsSecureString
$env:IAT_IT_PASSWORD = [System.Net.NetworkCredential]::new("", $secret).Password
Remove-Variable secret
python -m ingestion_pipeline.run_ingestion --verify
python -m retrieval_pipeline.test_retrieval --check
python -m agent_pipeline.run_agent --check
```

The supplied prior stages should pass. If the workshop schema is empty,
bootstrap with `python .\create_ingestion_table.py` followed by
`python -m ingestion_pipeline.run_ingestion`. No additional DB user is needed.

## 2. Check the three intentional failures

```powershell
python -m service_pipeline.test_service --check
```

Expected starter results:

```text
[PASS] Shared Python/SDK baseline.
[FAIL] R4-1: Configured chat router is registered on IATApp
[FAIL] R4-2: IATRequest accepts the message JSON contract
[FAIL] R4-3: IATResponse preserves the agent answer and error result
```

This imports the local IAT service, checks actual routes and validates sample
request/response models. It needs no running server, credentials or model/DB
calls. Repair only the three marked lines in `service_pipeline/app.py`.
Use [HINTS.md](HINTS.md) and [SDK_COMPONENTS.md](SDK_COMPONENTS.md).
Rerun the check after each fix; the remaining defects should still fail.

## 3. Start the service

From the repo root with environment and DB variables set:

```powershell
python -m uvicorn service_pipeline.app:app --host 127.0.0.1 --port 8001 --workers 1
```

Use one worker because conversation records are in memory and local model
runs are serialized. Do not use multiple workers for this workshop.
Restart the server with Ctrl+C and the same command after every service edit.

In a second terminal, check:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8001/ping"
```

Expect `api: OK`. `/ping` and `/ui/` work even in the starter; this does not
prove `/chat` is registered. While R4-1 is broken, `POST /chat` returns 404.
After R4-1 alone is fixed, the agreed request body still fails validation
with 422 because of R4-2. Once both pass, R4-3 still prevents answer text
from reaching the browser.

If port 8001 is already serving the main application, stop that server yourself
or choose a free port, for example 8002. Do not send workshop tests to the main
application. The verifier checks the server's Repo 4 OpenAPI title.

## 4. Verify the complete API flow

Leave the server running. In the second terminal, activate the shared
environment and run from this repo's root:

```powershell
python -m service_pipeline.test_service --verify --base-url "http://127.0.0.1:8001"
```

For a different port, change `--base-url` and the browser address accordingly.
The verifier uses the running server's credentials; the second terminal does
not need another copy of the password.

Verification checks health, server identity, frontend delivery, invalid
request rejection and unknown-conversation handling, then sends four requests:

| Request | Required evidence of success |
| --- | --- |
| Connect an existing Windows 11 VPN via Settings | Search tool returns CANDIDATES; nonempty cited answer, conversation ID, request ID and step record |
| Read the cited page and explain verification | Section tool returns FOUND; connection-status checks and a separate step, same conversation |
| Report the connection procedure as SKIPPED | Recording tool returns RECORDED; connection becomes SKIPPED while verification remains unreported |
| Prepare an escalation summary | Draft tool returns DRAFT_PREPARED; source references, reported/unreported outcomes and no submitted ticket |

The model chooses tools through IAT. These fixed verification requests are test
fixtures, not question-routing rules. Repeated searches are allowed; exact
wording, generated IDs and latency are not graded.

Only after all API and state checks pass will the terminal display:

```text
[PASS] Four API tool operations, conversation state, references and draft verified.
Congratulations! You completed Repo 4: IAT Service SDK.
```

Explanatory paragraphs describe each original defect, why it mattered and how
the correction restored the flow. No separate feedback Markdown file is used.
If inference or a tool fails, the verifier withholds completion feedback and
reports the failing response. CPU runs may take several minutes per question.

## 5. Present the frontend

Open **http://127.0.0.1:8001/ui/** after starting the service. Do not open the
HTML directly as a file. The page sends requests to `/chat` on the same host
and port and displays the answer, elapsed time, tools, steps, outcomes and draft.

Use **New conversation** before a separate scenario. Keep the same conversation
for the four follow-ups. Do not enter passwords or verification codes.
The UI's New conversation button starts a new session on the next message;
existing server sessions remain until server restart. All records are in memory.

The supplied UI displays model output as plain text, not executable HTML.
Markdown punctuation may remain visible; Markdown rendering is not an exercise.
API verification checks frontend delivery; confirm the presentation manually
in the browser as the final workshop step.

## Minimal contents

```text
README.md / HINTS.md / SDK_COMPONENTS.md
requirements.txt / .gitignore
local_embeddings.py / create_ingestion_table.py
knowledge-base/             Same PDFs, source register and cleaned JSON
ingestion_pipeline/         Completed Repo 1
retrieval_pipeline/         Completed Repo 2 and reviewed-page lookup
agent_pipeline/             Completed Repo 3 and four working tools
service_pipeline/
  __init__.py
  app.py                    Three marked defects; native IAT service and /chat
  test_service.py           Offline/live checks and executable feedback
frontend/
  index.html                Supplied working frontend
```

No changes to previous repos, installed SDKs or local model templates are
required. Evaluation SDK remains optional and is not part of this exercise.
