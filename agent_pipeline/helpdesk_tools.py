import asyncio
import json
from typing import Literal

from pydantic import BaseModel, Field

from iat_agent.lambdas.lambda_type import LambdaFunction

from agent_pipeline.helpdesk_session import HelpdeskSession
from retrieval_pipeline.helpdesk_retrieval import (
    search_support_knowledge,
)
from retrieval_pipeline.document_sections import (
    get_support_document_section,
)


class SearchSupportInput(BaseModel):
    question: str = Field(
        min_length=1,
        description="The employee's IT support question.",
    )


class DocumentSectionInput(BaseModel):
    document_id: str = Field(
        min_length=1,
        description=(
            "Exact reviewed document ID "
            "from search or the employee."
        ),
    )

    original_page: int = Field(
        ge=1,
        description="Original PDF page number.",
    )


class RecordOutcomeInput(BaseModel):
    step_id: str = Field(
        min_length=1,
        description=(
            "An existing step ID shown in this conversation."
        ),
    )

    result: Literal["SUCCESS", "FAILURE", "SKIPPED"] = Field(
        description=(
            "The outcome explicitly reported by the employee."
        ),
    )

    notes: str = Field(
        default="",
        description=(
            "Employee-reported details only; "
            "otherwise an empty string."
        ),
    )


class EscalationSummaryInput(BaseModel):
    """The summary tool reads all inputs from the current session."""

    pass


class SearchSupportKnowledge(LambdaFunction):
    def __call__(self, question: str) -> str:
        print("\n[Tool] search_support_knowledge")
        print("[Tool] Search question:", question)

        result = asyncio.run(
            search_support_knowledge(
                question=question,
                limit=3,
            )
        )

        print("[Tool] Retrieval status:", result["status"])

        for number, passage in enumerate(
            result.get("results", []),
            start=1,
        ):
            print(
                f"\n[Candidate {number}] "
                f"{passage['document_id']} "
                f"— page {passage['original_page']}"
            )
            print(passage["text"])

        if result["status"] != "CANDIDATES":
            return json.dumps(
                result,
                ensure_ascii=False,
            )

        fields = (
            "text",
            "document_id",
            "original_page",
            "source_reference",
            "product",
            "applicable_os",
            "excluded_os",
            "specialist_review_required_for",
        )

        payload = {
            "status": "CANDIDATES",
            "results": [
                {
                    key: passage[key]
                    for key in fields
                    if key in passage
                }
                for passage in result["results"]
            ],
        }

        return json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        )


class GetSupportDocumentSection(LambdaFunction):
    def __call__(
        self,
        document_id: str,
        original_page: int,
    ) -> str:
        print(
            "\n[Tool] get_support_document_section "
            f"document={document_id!r}, "
            f"page={original_page}"
        )

        result = get_support_document_section(
            document_id=document_id,
            original_page=original_page,
        )

        print("[Tool] Section status: FOUND")

        return json.dumps(
            {
                "status": "FOUND",
                **result,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )


class RecordTroubleshootingOutcome(LambdaFunction):
    def __call__(
        self,
        step_id: str,
        result: str,
        notes: str = "",
    ) -> str:
        if not isinstance(self.config, HelpdeskSession):
            raise RuntimeError(
                "The outcome tool has no conversation session."
            )

        print(
            "\n[Tool] record_troubleshooting_outcome "
            f"step={step_id!r}, result={result!r}"
        )

        receipt = self.config.record(
            step_id,
            result,
            notes,
        )

        print(
            "[Tool] Outcome status:",
            receipt["status"],
        )

        return json.dumps(
            receipt,
            ensure_ascii=False,
        )


class PrepareEscalationSummary(LambdaFunction):
    def __call__(self) -> str:
        if not isinstance(self.config, HelpdeskSession):
            raise RuntimeError(
                "The summary tool has no conversation session."
            )

        print("\n[Tool] prepare_escalation_summary")

        receipt = self.config.prepare_summary()

        print(
            "[Tool] Summary status:",
            receipt["status"],
        )

        return json.dumps(
            receipt,
            ensure_ascii=False,
        )