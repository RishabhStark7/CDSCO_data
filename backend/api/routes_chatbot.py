"""Local Ollama AI chatbot endpoints with deterministic grounding."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from backend.chatbot.rag import RegulatoryChatbot

router = APIRouter(prefix="/api/chat", tags=["chatbot"])


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    confirm_normalized: bool = Field(False)
    use_llm: bool = Field(True)
    drug_id: str | None = Field(None, description="Optional canonical drug ID or stable_uid to scope retrieval strictly to that drug")
    intended_use: str | None = Field(None, description="Optional intended-use filter (HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED)")


@router.get("/status")
def chatbot_status(request: Request):
    bot = RegulatoryChatbot(request.app.state.db)
    return bot.get_status()


@router.post("")
def ask_chatbot(request: Request, payload: ChatRequest):
    bot = RegulatoryChatbot(request.app.state.db)
    return bot.ask(
        question=payload.question,
        confirm_normalized=payload.confirm_normalized,
        use_llm=payload.use_llm,
        drug_id=payload.drug_id,
        intended_use=payload.intended_use,
    )
