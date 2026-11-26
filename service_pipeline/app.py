import asyncio
from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ConfigDict, Field, field_validator

from iat_service.iat_app import IATApp
from iat_service.router import IATRouter
from iat_service.models import (
    IATRequest,
    IATResponse,
    IATServiceConfig,
    IATAppRouters,
    IATRouterArgs,
)

from agent_pipeline.helpdesk_session import HelpdeskSession
from agent_pipeline.run_agent import (
    build_agent,
    run_turn,
)
from pathlib import Path
from fastapi.staticfiles import StaticFiles

class ChatRequest(IATRequest):
    model_config = ConfigDict(
        populate_by_name=False,
        validate_by_name=False,
        validate_by_alias=True,
        alias_generator=None,
    )

    message: str = Field(min_length=1, validation_alias="question")  # R4-2: Match the incoming JSON contract.
    conversation_id: str | None = None

    @field_validator("message")
    @classmethod
    def validate_message(cls, value):
        value = value.strip()

        if not value:
            raise ValueError(
                "Message must not be empty."
            )

        return value


class ChatResponse(IATResponse):
    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=None,
    )

    status: Literal["COMPLETE", "ERROR"]
    conversation_id: str
    request_id: str
    answer: str | None
    tools: list[dict]
    new_step_id: str | None
    steps: list[dict]
    recorded_outcomes: list[dict]
    escalation_summary: dict | None
    elapsed_seconds: float
    error: str | None


@dataclass
class Conversation:
    session: HelpdeskSession
    pipeline: object
    history: list = field(default_factory=list)


class HelpdeskService:
    def __init__(self):
        self.conversations = {}

        # Serialize local model runs for this CPU-based setup.
        self.lock = asyncio.Lock()

    async def chat(self, request):
        async with self.lock:
            conversation_id = request.conversation_id

            if conversation_id is None:
                session = HelpdeskSession()

                try:
                    pipeline = await build_agent(session)
                except Exception as error:
                    raise HTTPException(
                        status_code=503,
                        detail=(
                            "Agent initialization failed: "
                            f"{error}"
                        ),
                    ) from error

                conversation_id = (
                    "conv-" + uuid4().hex
                )

                conversation = Conversation(
                    session=session,
                    pipeline=pipeline,
                )

                self.conversations[
                    conversation_id
                ] = conversation

            else:
                conversation = self.conversations.get(
                    conversation_id
                )

                if conversation is None:
                    raise HTTPException(
                        status_code=404,
                        detail=(
                            "Unknown conversation ID. "
                            "Omit conversation_id to start "
                            "a new conversation."
                        ),
                    )

            details = {}

            conversation.history = await run_turn(
                pipeline=conversation.pipeline,
                session=conversation.session,
                history=conversation.history,
                question=request.message,
                details=details,
            )

            session = conversation.session

            return build_chat_response(details, conversation_id, session)


def build_chat_response(details, conversation_id, session):
    """The actual HTTP response mapper; also checked offline with sample data."""
    return ChatResponse(
        status=details["status"],
        conversation_id=conversation_id,
        request_id="req-" + uuid4().hex,
        answer="",  # R4-3: Return the completed agent answer.
        tools=details["tools"],
        new_step_id=details["new_step_id"],
        steps=list(session.steps.values()),
        recorded_outcomes=session.outcomes,
        escalation_summary=session.summaries[-1] if session.summaries else None,
        elapsed_seconds=details["elapsed_seconds"],
        error=details["error"],
    )


class ChatRouter(IATRouter):
    async def __call__(
        self,
        request: ChatRequest,
    ) -> ChatResponse:
        service = self.additional_kwargs[
            "helpdesk_service"
        ]

        return await service.chat(request)


service = HelpdeskService()

config = IATServiceConfig(
    routers={
        "chat": IATAppRouters(
            label="chat",
            router_class=ChatRouter,
            router_args=IATRouterArgs(
                path="/chat",
                methods=["POST"],
                response_model=ChatResponse,
            ),
            additional_kwargs={
                "helpdesk_service": service,
            },
        )
    }
)

iat_application = IATApp(
    config=config,
    router_args=[],  # R4-1: Register the configured application routers.
    middlewares=[],
    shutdown_hooks={},
    health_checks_calls={},
)

app = iat_application.app
app.title = "IT Support Workshop Repo 4"
app.version = "4.0.0"

FRONTEND_DIR = (
    Path(__file__).resolve().parents[1] / "frontend"
)

app.mount(
    "/ui",
    StaticFiles(
        directory=FRONTEND_DIR,
        html=True,
    ),
    name="ui",
)
