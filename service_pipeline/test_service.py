"""Offline Service SDK checks and a live, four-tool API verification."""
import argparse
import asyncio
import sys
import textwrap
from importlib.metadata import version

import httpx
from pydantic import ValidationError

from agent_pipeline.helpdesk_session import HelpdeskSession
from service_pipeline import app as api


def preflight():
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use the shared Python 3.12 environment from Repo 1.")
    for package, expected in {
        "iat-agent-sdk": "2.6.3", "iat-rag-ingestion-sdk": "3.0.6",
        "iat-rag-retrieval-sdk": "1.1.22", "iat-service-sdk": "1.1.26",
    }.items():
        if version(package) != expected:
            raise RuntimeError(f"Setup: {package} must be {expected}.")
    # OpenAPI includes nested routers across supported FastAPI representations.
    route_ok = "post" in api.app.openapi().get("paths", {}).get("/chat", {})
    try:
        request = api.ChatRequest.model_validate({"message": " Offline request ", "conversation_id": "conv-check"})
        request_ok = request.message == "Offline request" and request.conversation_id == "conv-check"
    except ValidationError:
        request_ok = False
    details = {
        "status": "COMPLETE", "answer": "Sample completed agent answer.",
        "tools": [{"name": "search_support_knowledge", "status": "CANDIDATES"}],
        "new_step_id": None, "elapsed_seconds": 1.25, "error": None,
    }
    session = HelpdeskSession()
    response = api.build_chat_response(details, "conv-check", session)
    failed_details = {**details, "status": "ERROR", "answer": None, "error": "Sample failure"}
    error_response = api.build_chat_response(failed_details, "conv-check", session)
    response_ok = (
        response.answer == details["answer"] and response.status == "COMPLETE"
        and response.tools == details["tools"] and response.conversation_id == "conv-check"
        and error_response.answer is None and error_response.error == "Sample failure"
    )
    checks = (
        ("R4-1", route_ok, "Configured chat router is registered on IATApp"),
        ("R4-2", request_ok, "IATRequest accepts the message JSON contract"),
        ("R4-3", response_ok, "IATResponse preserves the agent answer and error result"),
    )
    print("[PASS] Shared Python/SDK baseline.")
    for challenge, passed, label in checks:
        print(f"[{'PASS' if passed else 'FAIL'}] {challenge}: {label}")
    if not all(passed for _, passed, _ in checks):
        print("\nExercise incomplete. See the corresponding sections in HINTS.md.")
    print("Offline checks used local routes and sample models only.")
    print("No agent inference, embeddings, database access or HTTP requests were performed.")
    return all(passed for _, passed, _ in checks)


def print_feedback():
    print("\n" + "=" * 70)
    print("Congratulations! You completed Repo 4: IAT Service SDK.")
    lessons = (
        ("1. IATApp and router registration", """
         The chat router was defined in IATServiceConfig but the list passed
         to IATApp was empty. Configuration alone does not register an HTTP
         endpoint. Supplying the configured IATAppRouters lets IAT construct
         the IATRouter endpoint with its path, HTTP method, response model
         and HelpdeskService dependency. Verification reached POST /chat;
         a working /ping by itself would not prove that chat was registered.
         """),
        ("2. IATRequest and the incoming JSON contract", """
         The starter's message field required a different incoming JSON key.
         The frontend and agreed clients send message, so request validation
         rejected them before the agent could run. Matching the validation
         alias to the API contract lets IATRequest accept the message and
         optional conversation_id while retaining empty-message validation.
         Verification checked valid requests and rejected invalid bodies.
         """),
        ("3. IATResponse and returning the agent result", """
         The agent could complete successfully while the response mapper
         returned an empty answer. The service must transfer the actual agent
         result into IATResponse rather than just report COMPLETE. Verification
         checked usable answer text, tool records, IDs and follow-up state
         across four API turns. The frontend receives these same JSON fields
         and displays the answer, reported outcome and escalation draft.
         """),
    )
    for heading, explanation in lessons:
        print("\n" + heading)
        print(textwrap.fill(textwrap.dedent(explanation).strip(), width=76))
    print("\nVerified API flow: frontend contract -> IAT service -> IAT agent/tools")
    print("                  -> response model -> answer and conversation records.")
    print("The UI is served at /ui/. Open it for the final presentation check.")
    print("No ticket was submitted; conversation records remain in server memory.")
    print("=" * 70)


async def verify_api(client):
    """Verify the running Repo 4 server; never instantiate a separate agent here."""
    ping = await client.get("/ping")
    if ping.status_code != 200 or ping.json().get("api") != "OK":
        raise RuntimeError("Expected IAT /ping to return HTTP 200 with api=OK.")
    specification = await client.get("/openapi.json")
    specification.raise_for_status()
    if specification.json().get("info", {}).get("title") != "IT Support Workshop Repo 4":
        raise RuntimeError("This port is serving another application. Start the Repo 4 server.")
    ui = await client.get("/ui/")
    if ui.status_code != 200 or 'fetch("/chat"' not in ui.text or "IT Support Helpdesk" not in ui.text:
        raise RuntimeError("The supplied frontend was not served correctly at /ui/.")
    for body in ({}, {"message": "   "}, {"message": 42}):
        rejected = await client.post("/chat", json=body)
        if rejected.status_code != 422:
            raise RuntimeError("Invalid chat bodies must fail validation with HTTP 422.")
    unknown = await client.post("/chat", json={"message": "Follow-up", "conversation_id": "conv-does-not-exist"})
    if unknown.status_code != 404:
        raise RuntimeError("Unknown conversation IDs must return HTTP 404.")
    print("[PASS] IAT health, Repo 4 identity, frontend, request validation and unknown-session handling.")

    conversation_id = None
    request_ids = set()

    async def ask(message, tool, tool_status):
        nonlocal conversation_id
        print("\n[Verification request] " + message)
        body = {"message": message}
        if conversation_id:
            body["conversation_id"] = conversation_id
        response = await client.post("/chat", json=body)
        response.raise_for_status()
        data = response.json()
        # Validate the JSON seen by the browser against the actual response model.
        api.ChatResponse.model_validate(data)
        if data["status"] != "COMPLETE" or data["error"] is not None:
            raise RuntimeError(f"Agent did not complete: {data.get('error')}; tools={data.get('tools')}")
        if not isinstance(data["answer"], str) or not data["answer"].strip():
            raise RuntimeError("The service returned COMPLETE without usable answer text.")
        if not any(t["name"] == tool and t["status"] == tool_status for t in data["tools"]):
            raise RuntimeError(f"Expected completed tool activity: {tool} -> {tool_status}")
        if not data["conversation_id"].startswith("conv-"):
            raise RuntimeError("Missing conversation ID.")
        if conversation_id and data["conversation_id"] != conversation_id:
            raise RuntimeError("The service lost the conversation between requests.")
        conversation_id = data["conversation_id"]
        if not data["request_id"].startswith("req-") or data["request_id"] in request_ids:
            raise RuntimeError("Each request needs a distinct request ID.")
        request_ids.add(data["request_id"])
        print(f"[PASS] POST /chat: {tool} -> {tool_status}; conversation retained.")
        return data

    first = await ask(
        "I use Windows 11 and already have a Windows built-in VPN profile. "
        "How do I connect using Windows Settings?", "search_support_knowledge", "CANDIDATES",
    )
    connection_step = first["new_step_id"]
    if not connection_step or not any(s["step_id"] == connection_step for s in first["steps"]):
        raise RuntimeError("Expected the connection procedure's new step ID and step record.")
    if "MS_WINDOWS_VPN_001" not in first["answer"] or "https://support.microsoft.com/" not in first["answer"]:
        raise RuntimeError("The answer must preserve its reviewed document reference and source URL.")
    second = await ask(
        "Please read the complete reviewed page you cited and tell me how to verify "
        "that my VPN is connected. Give the verification checks as numbered steps.",
        "get_support_document_section", "FOUND",
    )
    verification_step = second["new_step_id"]
    if not verification_step or verification_step == connection_step or len(second["steps"]) != 2:
        raise RuntimeError("Expected a separate verification step in the same conversation.")
    if "connected" not in second["answer"].lower() or "shield" not in second["answer"].lower():
        raise RuntimeError("Expected both reviewed connection-verification checks in the answer.")
    third = await ask(f"{connection_step}: SKIPPED", "record_troubleshooting_outcome", "RECORDED")
    outcomes = third["recorded_outcomes"]
    if len(outcomes) != 1 or outcomes[0]["step_id"] != connection_step or outcomes[0]["result"] != "SKIPPED":
        raise RuntimeError("Only the reported connection step should have a SKIPPED outcome.")
    statuses = {s["step_id"]: s["status"] for s in third["steps"]}
    if statuses.get(connection_step) != "SKIPPED" or statuses.get(verification_step) != "SUGGESTED":
        raise RuntimeError("Skipped and unreported procedures were not kept distinct.")
    fourth = await ask(
        "Please prepare an escalation summary for my IT helpdesk. Include my VPN "
        "question, the connection procedure I reported as SKIPPED and the verification "
        "procedure with no reported outcome. Do not submit a ticket.",
        "prepare_escalation_summary", "DRAFT_PREPARED",
    )
    draft = fourth["escalation_summary"]
    if not draft or draft["status"] != "DRAFT" or draft["ticket_created"] is not False:
        raise RuntimeError("Expected a draft for review with no submitted ticket.")
    if draft["reported_outcomes"] != outcomes or draft["steps_without_reported_outcome"] != [verification_step]:
        raise RuntimeError("Escalation draft must preserve reported and unreported outcomes.")
    if {g["step_id"] for g in draft["guidance_shared"]} != {connection_step, verification_step}:
        raise RuntimeError("The draft must preserve both shared procedures.")
    if not all("MS_WINDOWS_VPN_001" in g["text"] and "https://support.microsoft.com/" in g["text"] for g in draft["guidance_shared"]):
        raise RuntimeError("The draft lost the reviewed source references.")
    reason = draft["reason_for_escalation_proposed"]
    if f"{connection_step}: SKIPPED" not in reason or f"{verification_step}: no employee-reported outcome" not in reason:
        raise RuntimeError("Escalation reason does not match actual step records.")
    print("[PASS] Four API tool operations, conversation state, references and draft verified.")
    print_feedback()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true", help="Offline checks; no running server required")
    modes.add_argument("--verify", action="store_true", help="Verify the running server and earn feedback")
    parser.add_argument("--base-url", default="http://127.0.0.1:8001", help="Repo 4 server address")
    args = parser.parse_args()
    if not preflight():
        return 1
    if args.check:
        print("\nOffline checks passed. Restart the server after edits, then run --verify.")
        return 0
    async with httpx.AsyncClient(base_url=args.base_url.rstrip("/"), timeout=600, trust_env=False) as client:
        await verify_api(client)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\nStopped. A sent request may already have completed on the server.")
        raise SystemExit(130)
    except Exception as error:
        print(f"\n[ERROR] {type(error).__name__}: {error}")
        print("Repo 4 completion feedback withheld: API verification has not passed.")
        raise SystemExit(1)
