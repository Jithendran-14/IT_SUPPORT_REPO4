# Repo 4 hints - IAT Service SDK

Repair only the three marked lines in `service_pipeline/app.py`. The agent,
tools, session handling, frontend and validation checks are supplied working.

```powershell
python -m service_pipeline.test_service --check
```

All three checks run independently, so you can see each repair take effect
without waiting for model inference. Do not modify checks to force PASS.

## R4-1 - Register the configured chat router

**SDK components:** `IATServiceConfig`, `IATAppRouters`, `IATRouterArgs`,
`IATRouter` and `IATApp`.

**Learning objective:** Connect endpoint definitions to the actual service.

**Hint:** The `config.routers` dictionary already contains the chat endpoint.
Inspect `router_args` passed to `IATApp`. Which list of configured router
definitions should IAT instantiate? The built-in ping route is registered
separately, so a passing `/ping` does not prove chat was registered.

**Expected:** R4-1 PASS; `POST /chat` is registered. R4-2 and R4-3 remain FAIL
until repaired. Restart a running server after changes.

## R4-2 - Accept the agreed message key

**SDK components:** `IATRequest` with Pydantic `Field` and request validation.

**Learning objective:** Match the request model to the JSON contract used by
the browser and API client.

**Hint:** The frontend sends `{"message": "...", "conversation_id": "..."}`;
the conversation ID is optional for the first request. Inspect the
`validation_alias` on `ChatRequest.message`. This model disables population
by Python field name when a validation alias is supplied, so that alias
decides which incoming key is accepted. Correct this field's alias rather
than changing clients or weakening validation.

**Expected:** R4-2 PASS. A valid `message` body is accepted; absent, non-string
or whitespace-only messages still receive HTTP 422. The remaining answer
mapping check stays FAIL until R4-3 is fixed.

## R4-3 - Return the agent's answer

**SDK components:** `IATResponse`, `IATRouterArgs.response_model` and response
serialization. The field mapping itself is application code.

**Learning objective:** Transfer the actual agent result into the response
model consumed by the frontend.

**Hint:** `run_turn()` fills `details`, including `status`, `answer` and
`error`. `build_chat_response()` is the mapper used by `/chat`. Compare its
`answer` value with the actual agent result. Preserve both completed answer
text and `None` when the agent did not complete; do not insert a fixed answer.

**Expected:** R4-3 PASS. A completed response contains real answer text; an
error response retains its error and completed tool records.

## Finish

With all three checks passing, restart the server on the chosen free port,
then run:

```powershell
python -m service_pipeline.test_service --verify --base-url "http://127.0.0.1:8001"
```

Only successful API verification earns terminal congratulations and detailed
learning feedback. Open `/ui/` on the same port for the final browser check.
No model/template tuning, database reset, custom agent routing or additional
SDK installation is an intentional part of these three repairs.
