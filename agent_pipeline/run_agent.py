import argparse
import asyncio
import json
import logging
import os
import re
import sys
import textwrap
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import yaml

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    ToolMessage,
)
from iat_agent.interfaces.interfaces import (
    ConfigCrate,
    InputCrate,
)
from iat_agent.pipelines.pipeline import IATAgentPipeline

from agent_pipeline.helpdesk_session import (
    HelpdeskSession,
    format_summary,
    remove_step_labels,
)
from agent_pipeline.helpdesk_tools import (
    SearchSupportInput,
    DocumentSectionInput,
    RecordOutcomeInput,
    EscalationSummaryInput,
)


CONFIG_PATH = (
    Path(__file__).resolve().parent / "agent_config.yaml"
)

TURN_TIMEOUT_SECONDS = 420
HISTORY_EXCHANGES = 2
RUNTIME_GRAPH_LABEL = "helpdesk_graph"

TOOL_NAMES = {
    "search_support_knowledge",
    "get_support_document_section",
    "record_troubleshooting_outcome",
    "prepare_escalation_summary",
}


def show_json(value):
    print(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


async def build_agent(session):
    if not preflight():
        raise RuntimeError("Repair the three Repo 3 connections first. See HINTS.md.")

    for name in (
        "IAT_IT_USER",
        "IAT_IT_PASSWORD",
        "IAT_IT_DSN",
    ):
        if not os.environ.get(name):
            raise RuntimeError(
                f"Missing environment variable: {name}"
            )

    if os.environ["IAT_IT_USER"].upper() != "IT_SUPPORT_WORKSHOP":
        raise RuntimeError(
            "Use the IT_SUPPORT_WORKSHOP database user."
        )

    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        config = ConfigCrate(**yaml.safe_load(file))

    schemas = {
        "search_support_knowledge": SearchSupportInput,
        "get_support_document_section": DocumentSectionInput,
        "record_troubleshooting_outcome": RecordOutcomeInput,
        "prepare_escalation_summary": EscalationSummaryInput,
    }

    for name, schema in schemas.items():
        config.lambdas[name].lambda_schema = schema

    for name in (
        "record_troubleshooting_outcome",
        "prepare_escalation_summary",
    ):
        config.lambdas[name].config = session

    print("Building IAT agent...")
    print("Model:", config.llms["local_model"].model)
    print("Tools:", ", ".join(sorted(TOOL_NAMES)))

    pipeline = await IATAgentPipeline.instantiate(config)

    logging.getLogger("iat-agent").setLevel(logging.WARNING)

    return pipeline


async def run_turn(
    pipeline,
    session,
    history,
    question,
    details=None,
):
    started = perf_counter()

    if details is None:
        details = {}

    details.update(
        status="ERROR",
        answer=None,
        error=None,
        tools=[],
        tool_results=[],
        new_step_id=None,
        elapsed_seconds=0.0,
    )

    outcome_count = len(session.outcomes)
    summary_count = len(session.summaries)

    session.add_employee_message(question)

    human = HumanMessage(
        content=question,
        id=uuid4().hex,
    )

    inputs = [*history, human]
    input_ids = {message.id for message in inputs}

    remembered_answer = (
        "No completed answer was available for this turn."
    )

    try:
        result = await asyncio.wait_for(
            pipeline.lowcode_pipeline_async(
                pipeline_input=InputCrate(
                    pipeline_placeholders={
                        "messages": inputs,
                    }
                ),
                predefined_runtime_graph_label=RUNTIME_GRAPH_LABEL,
                framework_config={
                    "recursion_limit": 8,
                },
            ),
            timeout=TURN_TIMEOUT_SECONDS,
        )

        messages = result.output["messages"]

        model_messages = [
            message
            for message in messages
            if isinstance(message, AIMessage)
            and message.id not in input_ids
        ]

        for number, message in enumerate(
            model_messages,
            start=1,
        ):
            usage = message.usage_metadata or {}
            metadata = message.response_metadata or {}

            print(
                f"\n[Model {number}] "
                f"input_tokens={usage.get('input_tokens')} "
                f"output_tokens={usage.get('output_tokens')} "
                f"finish={metadata.get('finish_reason')}"
            )

            if metadata.get("finish_reason") == "length":
                print(
                    "\n[Diagnostic only — incomplete model response]"
                )

                show_json(
                    message.model_dump(
                        include={
                            "content",
                            "tool_calls",
                            "invalid_tool_calls",
                            "additional_kwargs",
                        }
                    )
                )

                print("[End diagnostic]")

        evidence_returned = False
        confirmations = []

        for message in messages:
            if not isinstance(message, ToolMessage):
                continue

            if message.name not in TOOL_NAMES:
                continue

            try:
                payload = json.loads(message.content)
            except (TypeError, ValueError):
                payload = {}

            if not isinstance(payload, dict):
                payload = {}

            status = payload.get(
                "status",
                getattr(message, "status", "unknown"),
            )

            print(
                f"[Tool result] {message.name}: {status}"
            )

            details["tools"].append(
                {
                    "name": message.name,
                    "status": status,
                }
            )

            details["tool_results"].append({"name": message.name, "payload": payload})

            if message.name in {
                "record_troubleshooting_outcome",
                "prepare_escalation_summary",
            }:
                confirmation = payload.get("confirmation")

                if (
                    isinstance(confirmation, str)
                    and confirmation.strip()
                ):
                    confirmations.append(
                        confirmation.strip()
                    )

            if (
                getattr(message, "status", None) == "error"
                or status == "ERROR"
            ):
                raise RuntimeError(
                    f"Tool failed: {message.name}"
                    f"Details: {message.content}"
                )

            if (
                message.name in {
                    "search_support_knowledge",
                    "get_support_document_section",
                }
                and status in {"CANDIDATES", "FOUND"}
            ):
                evidence_returned = True

        if any(
            (message.response_metadata or {}).get(
                "finish_reason"
            ) == "length"
            for message in model_messages
        ):
            raise RuntimeError(
                "The model reached its generation limit. "
                "No completed answer is displayed. "
                "See the diagnostic block above."
            )

        if not model_messages or not messages:
            raise RuntimeError(
                "No new assistant response was returned."
            )

        final = messages[-1]

        if not isinstance(final, AIMessage):
            raise RuntimeError(
                "No final assistant message was returned."
            )

        if final.tool_calls or final.invalid_tool_calls:
            raise RuntimeError(
                "The response has an unfinished or invalid tool call."
            )

        if not isinstance(final.content, str):
            raise RuntimeError(
                "The final answer was not plain text."
            )

        answer = final.content

        if "</think>" in answer:
            answer = answer.rsplit("</think>", 1)[1]
        elif "<think>" in answer:
            raise RuntimeError(
                "The response contains unfinished thinking."
            )

        answer = answer.strip()

        if evidence_returned:
            answer = remove_step_labels(answer)

        elif confirmations:
            # Format actual tool receipts for operation-only turns.
            # Tool selection and execution remain in the IAT agent.
            answer = "\n".join(
                dict.fromkeys(confirmations)
            )

        if not answer:
            raise RuntimeError(
                "The model returned no completed answer."
            )

        print("\nAssistant:\n" + answer)
        remembered_answer = answer

        if evidence_returned:
            step_id = session.add_guidance(
                answer,
                track_as_step=bool(
                    re.search(
                        r"^\s*\d+[.)]\s+",
                        answer,
                        flags=re.MULTILINE,
                    )
                ),
            )

            if step_id:
                print(f"\n[Step ID] {step_id}")

                print(
                    f"When ready, report: {step_id}: "
                    "SUCCESS, FAILURE or SKIPPED"
                )

                remembered_answer += (
                    f"\n[Step ID] {step_id}"
                )

                details["new_step_id"] = step_id

        details["status"] = "COMPLETE"
        details["answer"] = answer

    except asyncio.TimeoutError:
        details["error"] = (
            f"The turn exceeded {TURN_TIMEOUT_SECONDS} seconds."
        )

        print("\n[Error] " + details["error"])

    except Exception as error:
        details["error"] = (
            f"{type(error).__name__}: {error}"
        )

        print("\n[Error] " + details["error"])

    finally:
        # Completed tool operations remain visible
        # if a later model call fails.
        for outcome in session.outcomes[outcome_count:]:
            print(
                f"\n[Outcome recorded] "
                f"{outcome['step_id']}: "
                f"{outcome['result']} "
                "(employee reported)"
            )

        for draft in session.summaries[summary_count:]:
            print("\n" + format_summary(draft))

            remembered_answer += (
                f"\n[Summary ID] {draft['summary_id']}"
            )

        details["elapsed_seconds"] = round(
            perf_counter() - started,
            2,
        )

        print(
            f"\n[Timing] "
            f"{details['elapsed_seconds']:.2f} seconds"
        )

    history.extend(
        [
            human,
            AIMessage(
                content=remembered_answer,
                id=uuid4().hex,
            ),
        ]
    )

    return history[-2 * HISTORY_EXCHANGES:]


def preflight():
    """Check the actual prompt, agent bindings and selected graph offline."""
    expected_versions = {
        "iat-agent-sdk": "2.6.3", "iat-rag-ingestion-sdk": "3.0.6",
        "iat-rag-retrieval-sdk": "1.1.22", "iat-service-sdk": "1.1.26",
    }
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use the shared Python 3.12 environment from Repo 1.")
    for package, expected in expected_versions.items():
        if version(package) != expected:
            raise RuntimeError(f"Setup: {package} must be {expected}.")
    with CONFIG_PATH.open(encoding="utf-8") as file:
        raw = yaml.safe_load(file)
    prompt = raw["prompts"]["support_prompt"]
    bindings = raw["agents"]["assistant"].get("tools") or []
    checks = (
        ("R3-1", prompt["prompt_snippets"].get("PLACEHOLDER") == "{messages}",
         "Prompt placeholder matches InputCrate messages"),
        ("R3-2", set(bindings) == TOOL_NAMES and TOOL_NAMES <= set(raw.get("lambdas", {})),
         "Four declared tools are bound to the REACT agent"),
        ("R3-3", RUNTIME_GRAPH_LABEL in raw.get("graphs", {})
         and RUNTIME_GRAPH_LABEL in raw.get("graph_states", {}),
         "Runtime graph label matches the configured graph/state"),
    )
    print("[PASS] Shared Python/SDK baseline.")
    for challenge, passed, label in checks:
        print(f"[{'PASS' if passed else 'FAIL'}] {challenge}: {label}")
    passed = all(item[1] for item in checks)
    if not passed:
        print("\nExercise incomplete. See HINTS.md; repair the marked integration points.")
    print("Offline checks made no model, embedding or database calls.")
    return passed


def print_feedback():
    print("\n" + "=" * 70)
    print("Congratulations! You completed Repo 3: IAT Agent SDK.")
    lessons = (
        ("1. Prompt and message state", """
         The starter asked the prompt for a question placeholder, while the
         runner supplied a messages list through InputCrate. Matching the
         placeholder to that input lets IAT insert the current question and
         recent conversation messages into the role prompt. The verification
         exercised follow-up requests with the same conversation history.
         """),
        ("2. Lambda definitions and agent tool bindings", """
         The four LambdaFunction implementations and their schemas were
         present, but the assistant's tool list was empty. Declaring a lambda
         alone does not make it available to this REACT agent. Binding the
         tools lets IAT expose their schemas, execute model-selected calls
         and return tool messages to Qwen. Verification observed actual tool
         results for search, page lookup, outcome recording and a draft.
         """),
        ("3. Configured graph and runtime selection", """
         The starter selected a graph label that did not exist in the YAML.
         The runtime label identifies the configured graph to execute; it
         must agree with the graph and its message-state configuration. After
         this correction, IATAgentPipeline ran the existing REACT workflow.
         No application router chose the tools in place of the IAT agent.
         """),
    )
    for heading, explanation in lessons:
        print("\n" + heading)
        print(textwrap.fill(textwrap.dedent(explanation).strip(), width=76))
    print("\nVerified: four IAT-selected tools, cited guidance, a SKIPPED report,")
    print("and a stored escalation draft with no invented completion or ticket.")
    print("Session records remain in memory only. This is a workshop baseline.")
    print("Keep the shared environment and workshop schema for Repo 4.")
    print("=" * 70)


async def verify_workflow(pipeline, session):
    """Live smoke test: ordinary requests, actual IAT calls and stored records."""
    history = []

    async def ask(question, tool, status):
        nonlocal history
        print("\n[Verification request] " + question)
        details = {}
        history = await run_turn(pipeline, session, history, question, details)
        if details["status"] != "COMPLETE":
            raise RuntimeError(details["error"] or "Agent turn did not complete.")
        receipts = [item["payload"] for item in details["tool_results"] if item["name"] == tool]
        matches = [receipt for receipt in receipts if receipt.get("status") == status]
        if not matches:
            raise RuntimeError(f"Verification needs an actual {tool}: {status} tool result.")
        print(f"[PASS] Native IAT tool execution: {tool} -> {status}")
        return details, matches

    first, passages = await ask(
        "I use Windows 11 and already have a Windows built-in VPN profile. "
        "How do I connect using Windows Settings?",
        "search_support_knowledge", "CANDIDATES",
    )
    step_id = first["new_step_id"]
    if not step_id or step_id not in session.steps:
        raise RuntimeError("Expected a tracked, numbered connection procedure.")
    if not any(
        p.get("document_id") == "MS_WINDOWS_VPN_001" and p.get("original_page") == 4
        and "Connect to a VPN from the Windows Settings page" in p.get("text", "")
        for response in passages for p in response.get("results", [])
    ):
        raise RuntimeError("Search did not return the reviewed Windows Settings connection passage.")
    if "MS_WINDOWS_VPN_001" not in first["answer"] or "https://support.microsoft.com/" not in first["answer"]:
        raise RuntimeError("Connection guidance must include its document and source URL.")

    second, pages = await ask(
        "Please read the complete reviewed page you cited and tell me how to "
        "verify that my VPN is connected. Give the verification checks as numbered steps.",
        "get_support_document_section", "FOUND",
    )
    if not any(p.get("document_id") == "MS_WINDOWS_VPN_001" and p.get("original_page") == 4
               and "Connected" in p.get("text", "") and "blue shield" in p.get("text", "").lower()
               for p in pages):
        raise RuntimeError("The section tool must return the complete reviewed VPN page 4.")
    verification_step = second["new_step_id"]
    if not verification_step or verification_step == step_id:
        raise RuntimeError("Expected a separate tracked verification procedure.")
    if "connected" not in second["answer"].lower() or "shield" not in second["answer"].lower():
        raise RuntimeError("The verification answer must include both reviewed status checks.")

    await ask(f"{step_id}: SKIPPED", "record_troubleshooting_outcome", "RECORDED")
    if len(session.outcomes) != 1 or session.outcomes[0]["step_id"] != step_id or session.outcomes[0]["result"] != "SKIPPED":
        raise RuntimeError("Only the employee-reported connection outcome should be recorded.")
    if session.steps[step_id]["status"] != "SKIPPED" or session.steps[verification_step]["status"] != "SUGGESTED":
        raise RuntimeError("Skipped and unreported steps must retain distinct statuses.")

    await ask(
        "Please prepare an escalation summary for my IT helpdesk. Include my VPN "
        "question, the connection procedure I reported as SKIPPED, and the verification "
        "procedure with no reported outcome. Do not submit a ticket.",
        "prepare_escalation_summary", "DRAFT_PREPARED",
    )
    if len(session.summaries) != 1:
        raise RuntimeError("Expected one stored escalation draft.")
    draft = session.summaries[0]
    if (draft["status"] != "DRAFT" or draft["ticket_created"] is not False
        or draft["reported_outcomes"] != session.outcomes
        or draft["steps_without_reported_outcome"] != [verification_step]
        or draft["guidance_shared"] != session.guidance):
        raise RuntimeError("Draft does not match the actual conversation records.")
    reason = draft["reason_for_escalation_proposed"]
    if f"{step_id}: SKIPPED" not in reason or f"{verification_step}: no employee-reported outcome" not in reason:
        raise RuntimeError("Escalation reason must reflect the recorded step states.")
    print("[PASS] Draft references, skipped outcome and unreported procedure verified.")
    print_feedback()


async def main():
    parser = argparse.ArgumentParser(
        description="Local IAT helpdesk assistant."
    )

    parser.add_argument(
        "question",
        nargs="?",
        help=(
            "Optional single question; "
            "omit for interactive mode."
        ),
    )

    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Offline checks; no model or database calls")
    modes.add_argument("--verify", action="store_true", help="Live four-tool conversation and completion feedback")
    args = parser.parse_args()
    if args.question is not None and (args.check or args.verify):
        parser.error("Use a question, --check, or --verify separately.")
    if args.check:
        return 0 if preflight() else 1

    session = HelpdeskSession()
    pipeline = await build_agent(session)
    history = []

    if args.verify:
        await verify_workflow(pipeline, session)
        return 0

    if args.question is not None:
        if not args.question.strip():
            raise ValueError(
                "Question must not be empty."
            )

        details = {}
        await run_turn(
            pipeline,
            session,
            history,
            args.question.strip(),
            details,
        )
        return 0 if details["status"] == "COMPLETE" else 1

    print("\nIT Support Helpdesk Assistant")

    print(
        "Commands: /reset, /steps, /outcomes, "
        "/summaries, /exit"
    )

    print(
        "The last two exchanges are sent "
        "as conversation history."
    )

    print(
        "Session records and drafts are held "
        "in memory until reset or exit."
    )

    print(
        "Use /reset when starting a different issue."
    )

    print(
        "One numbered procedure is tracked as one step."
    )

    print(
        "Escalation summaries are drafts; "
        "no tickets are submitted."
    )

    print(
        "Do not enter passwords or verification codes."
    )

    while True:
        try:
            question = input("\nYou: ").strip()
        except EOFError:
            break

        if not question:
            continue

        command = question.lower()

        if command == "/exit":
            break

        if command == "/reset":
            session.reset()
            history.clear()

            print(
                "Assistant: Conversation, steps, "
                "outcomes and drafts cleared."
            )
            continue

        if command == "/steps":
            show_json(
                list(session.steps.values())
            )
            continue

        if command == "/outcomes":
            show_json(session.outcomes)
            continue

        if command == "/summaries":
            if not session.summaries:
                print(
                    "No escalation drafts have been prepared."
                )

            for draft in session.summaries:
                print("\n" + format_summary(draft))

            continue

        if question.startswith("/"):
            print(
                "Use /reset, /steps, /outcomes, "
                "/summaries or /exit."
            )
            continue

        history = await run_turn(
            pipeline,
            session,
            history,
            question,
        )


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))

    except KeyboardInterrupt:
        print(
            "\nStopped. In-memory records are not saved."
        )

    except Exception as error:
        print(
            f"\n[Error] {type(error).__name__}: {error}"
        )

        raise SystemExit(1)