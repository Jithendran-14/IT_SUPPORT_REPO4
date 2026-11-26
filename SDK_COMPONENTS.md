# Repo 4 - SDK components used

Repo 4 teaches the IAT Service SDK around the completed native IAT agent.
The three repair targets are service registration and request/response contracts.

## Service SDK components

| Component | Use in `service_pipeline/app.py` | Purpose |
| --- | --- | --- |
| `IATServiceConfig` | `config` | Holds the application router definitions; no extra service-managed DB pool is configured |
| `IATAppRouters` | Chat router definition | Connects a label, router class, endpoint arguments and additional dependencies |
| `IATRouterArgs` | `/chat`, POST, `ChatResponse` | Describes the HTTP route and serialized response model |
| `IATRouter` | `ChatRouter` | Registers its typed `__call__` as an HTTP endpoint through the SDK |
| `additional_kwargs` | Injects `helpdesk_service` | Makes the shared application service available to the router instance |
| `IATApp` | `iat_application` | Builds the underlying FastAPI app, supplied routers, health endpoints, default middleware and exception handling; R4-1 repairs its router list |
| `IATRequest` | `ChatRequest` | Base request model; the app adds message validation and optional conversation identity; R4-2 repairs the incoming field alias |
| `IATResponse` | `ChatResponse` | Base response model; the app specifies answers, tool activity and records; R4-3 repairs the mapping of the agent answer into this model |
| Built-in `/ping` | SDK health route | Reports API availability with `api: OK`; does not prove DB/model health or successful chat |

Pydantic supplies field/alias validation. FastAPI, used by IAT Service SDK,
validates and serializes the typed route. `build_chat_response()` is application
mapping code, not a built-in SDK method. Uvicorn runs the resulting ASGI app.

## How one request works

```text
Browser sends POST /chat: message + optional conversation_id
  -> IAT route and IATRequest validate the body
  -> ChatRouter obtains the shared HelpdeskService
  -> New or existing in-memory conversation is selected
  -> IATAgentPipeline runs the existing REACT graph with local Qwen
  -> Model-selected tools execute and return their results to the agent
  -> build_chat_response maps actual answer, tool records and session state
  -> IATResponse is serialized as JSON
  -> Browser displays the returned answer and records
```

`conversation_id` identifies the application session. `request_id` identifies
one chat response. IAT middleware may also expose its own tracing/request ID;
the application IDs are not advertised as the SDK's tracing implementation.

`HelpdeskService`, its asyncio lock, `Conversation` and `HelpdeskSession` are
application code. One server worker owns the conversations; restarts lose
them. The lock serializes local CPU model work. No persistent conversation
database, Redis service, ticketing integration or external logging setup is
required by this workshop.

## Completed SDK layers

| Layer | Supplied working components |
| --- | --- |
| Ingestion SDK | Pipeline, loader, parsing/chunking and Oracle indexing, with reviewed-JSON and local embedding adapters |
| Retrieval SDK | `RetrievalQueryConfig`, `IATRAGRetriever`, `SearchResult`; local query vector and metadata mapping |
| Agent SDK | `ConfigCrate`, role prompt, four lambda definitions and schemas, REACT agent, Messages state, graph, `InputCrate`, `IATAgentPipeline` |
| Common SDK | `OracleDB`, `IATDBConfig` used by retrieval |
| Service SDK | The typed API and application/route setup described above |

The four agent tools remain `search_support_knowledge`,
`get_support_document_section`, `record_troubleshooting_outcome` and
`prepare_escalation_summary`. Page lookup and in-memory record/draft actions
are application tool implementations. IAT still selects and dispatches them;
the HTTP endpoint does not replace that flow with a hardcoded question router.

Ollama runs `qwen3:4b` through its local OpenAI-compatible endpoint and
`qwen3-embedding:0.6b` for 1024-dimensional vectors. Oracle holds the 16-chunk
workshop corpus under `IT_SUPPORT_WORKSHOP` in `FREEPDB1`. No OCI authentication
or OpenAI cloud account is used by this local path.

## Frontend and executable feedback

The supplied plain HTML/CSS/JavaScript page is served at `/ui/` using FastAPI's
`StaticFiles`, which is not an IAT-specific UI component. It posts to the same
origin's `/chat` and displays the response contract. No Node build or additional
frontend package is required. The frontend is not an intentional repair target.

`service_pipeline/test_service.py` is application workshop code:

| Mode | What it proves |
| --- | --- |
| `--check` | Actual local route registration and sample request/response contracts; no model, DB or HTTP calls |
| `--verify` | Running Repo 4 API health/identity, frontend delivery, invalid request rejection, four real API tool operations and preserved conversation/draft state |

Congratulations and explanatory paragraphs are executable terminal output and
appear only after API verification. Frontend delivery is checked automatically;
the final visual presentation is checked manually in the browser. This smoke
test does not guarantee every possible question or a production deployment.
Evaluation SDK is optional and is not used here.
