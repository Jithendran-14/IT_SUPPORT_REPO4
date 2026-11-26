import re
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4


def remove_step_labels(text):
    """Remove model-added ID label lines, preserving the guidance itself."""
    lines = []

    for line in text.splitlines():
        plain = (
            line.strip()
            .replace("**", "")
            .replace("`", "")
        )

        if re.fullmatch(
            r"(?:Step ID|\[Step ID\])\s*:?\s*step-[a-z0-9-]+[.!]?",
            plain,
            flags=re.IGNORECASE,
        ):
            continue

        lines.append(line)

    return "\n".join(lines).strip()


class HelpdeskSession:
    """One CLI/API conversation. All records are held in memory."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.employee_messages = []
        self.steps = {}
        self.guidance = []
        self.outcomes = []
        self.summaries = []

    def add_employee_message(self, text):
        self.employee_messages.append(text)

    def add_guidance(self, answer, track_as_step=False):
        step_id = None

        if track_as_step:
            step_id = "step-" + uuid4().hex[:12]

            self.steps[step_id] = {
                "step_id": step_id,
                "instruction": answer,
                "status": "SUGGESTED",
            }

        self.guidance.append(
            {
                "step_id": step_id,
                "text": answer,
            }
        )

        return step_id

    def record(self, step_id, result, notes=""):
        if step_id not in self.steps:
            return {
                "status": "REJECTED",
                "reason": "Unknown step ID in this conversation.",
                "confirmation": (
                    "No outcome was recorded: unknown step ID. "
                    "Use a step ID from this conversation."
                ),
            }

        if result not in {"SUCCESS", "FAILURE", "SKIPPED"}:
            return {
                "status": "REJECTED",
                "reason": "Use SUCCESS, FAILURE or SKIPPED.",
                "confirmation": (
                    "No outcome was recorded. "
                    "Use SUCCESS, FAILURE or SKIPPED."
                ),
            }

        previous = next(
            (
                item
                for item in reversed(self.outcomes)
                if item["step_id"] == step_id
            ),
            None,
        )

        if (
            previous
            and previous["result"] == result
            and previous["notes"] == notes
        ):
            return {
                "status": "ALREADY_RECORDED",
                "outcome": dict(previous),
                "confirmation": (
                    f"{step_id} is already recorded as {result} "
                    "(employee reported)."
                ),
            }

        outcome = {
            "step_id": step_id,
            "result": result,
            "notes": notes,
            "reported_at": datetime.now(timezone.utc).isoformat(),
            "basis": "EMPLOYEE_REPORTED",
        }

        self.outcomes.append(outcome)
        self.steps[step_id]["status"] = result

        return {
            "status": "RECORDED",
            "outcome": dict(outcome),
            "confirmation": (
                f"Recorded {step_id} as {result} "
                "(employee reported)."
            ),
        }

    def prepare_summary(self):
        if not self.employee_messages:
            return {
                "status": "REJECTED",
                "reason": "No employee issue has been recorded.",
                "confirmation": (
                    "No draft was prepared because no employee "
                    "issue has been recorded."
                ),
            }

        latest = {}

        for outcome in self.outcomes:
            latest[outcome["step_id"]] = outcome

        reason_lines = [
            "Review requested for the employee-reported IT issue.",
            "Current step records:",
        ]

        for step_id in self.steps:
            outcome = latest.get(step_id)

            if outcome is None:
                reason_lines.append(
                    f"- {step_id}: no employee-reported outcome."
                )
            else:
                reason_lines.append(
                    f"- {step_id}: {outcome['result']} "
                    "(latest employee report)."
                )

        if not self.steps:
            reason_lines.append(
                "- No tracked procedures are recorded."
            )

        draft = {
            "summary_id": "summary-" + uuid4().hex[:12],
            "status": "DRAFT",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "issue_employee_reported": self.employee_messages[0],
            "details_employee_reported": list(
                self.employee_messages[1:]
            ),
            "guidance_shared": deepcopy(self.guidance),
            "reported_outcomes": deepcopy(self.outcomes),
            "steps_without_reported_outcome": [
                step_id
                for step_id in self.steps
                if step_id not in latest
            ],
            # Existing API field retained for frontend compatibility.
            "reason_for_escalation_proposed": "\n".join(
                reason_lines
            ),
            "unresolved_questions": [
                "What is the cause of the reported issue?",
                (
                    "What next action should an authorized "
                    "specialist recommend?"
                ),
            ],
            "root_cause": "Not established by this assistant.",
            "ticket_created": False,
        }

        self.summaries.append(draft)

        return {
            "status": "DRAFT_PREPARED",
            "summary_id": draft["summary_id"],
            "guidance_items": len(draft["guidance_shared"]),
            "reported_outcomes": len(draft["reported_outcomes"]),
            "ticket_created": False,
            "confirmation": (
                f"Escalation draft {draft['summary_id']} "
                "is ready for review. "
                "No ticket has been created or submitted."
            ),
        }


def format_summary(draft):
    lines = [
        "Escalation summary — DRAFT FOR REVIEW",
        f"Summary ID: {draft['summary_id']}",
        f"Created: {draft['created_at']}",
        "",
        "Issue (employee reported):",
        draft["issue_employee_reported"],
        "",
        (
            "Details gathered "
            "(subsequent employee messages; unverified):"
        ),
    ]

    details = draft["details_employee_reported"]

    lines.extend(
        f"- {text}"
        for text in details
    )

    if not details:
        lines.append(
            "- No additional details reported."
        )

    lines.extend(
        [
            "",
            "Guidance shared, including references as displayed:",
            "Showing guidance does not mean it was attempted.",
        ]
    )

    for item in draft["guidance_shared"]:
        label = item["step_id"] or "Unnumbered guidance"

        lines.extend(
            [
                f"\n[{label}]",
                item["text"],
            ]
        )

    if not draft["guidance_shared"]:
        lines.append(
            "- No documentation-based guidance was displayed."
        )

    lines.extend(
        [
            "",
            (
                "Troubleshooting outcomes "
                "(employee reported; unverified):"
            ),
        ]
    )

    for item in draft["reported_outcomes"]:
        lines.append(
            f"- {item['step_id']}: {item['result']} "
            f"at {item['reported_at']}"
        )

        if item["result"] == "SKIPPED":
            lines.append(
                "  Skipped; not counted as an attempted procedure."
            )

        if item["notes"]:
            lines.append(
                f"  Employee-reported notes: {item['notes']}"
            )

    if not draft["reported_outcomes"]:
        lines.append(
            "- No step outcomes recorded; "
            "no troubleshooting attempts are inferred."
        )

    for step_id in draft["steps_without_reported_outcome"]:
        lines.append(
            f"- {step_id}: no outcome reported."
        )

    lines.extend(
        [
            "",
            "Reason for escalation (proposed; review before sharing):",
            draft["reason_for_escalation_proposed"],
            "",
            "Unresolved questions for specialist review:",
        ]
    )

    lines.extend(
        f"- {text}"
        for text in draft["unresolved_questions"]
    )

    lines.extend(
        [
            "",
            "Root cause: " + draft["root_cause"],
            "No ticket has been created or submitted.",
            (
                "Review this draft before sharing it "
                "with authorized IT support."
            ),
        ]
    )

    return "\n".join(lines)