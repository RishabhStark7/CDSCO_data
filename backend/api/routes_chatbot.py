"""Local Ollama AI chatbot endpoints with deterministic grounding."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from backend.chatbot.rag import RegulatoryChatbot

router = APIRouter(prefix="/api/chat", tags=["chatbot"])


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    confirm_normalized: bool = Field(False)


@router.get("/status")
def chatbot_status(request: Request):
    bot = RegulatoryChatbot(request.app.state.db)
    return bot.get_status()


@router.post("")
def ask_chatbot(request: Request, payload: ChatRequest):
    bot = RegulatoryChatbot(request.app.state.db)
    return bot.ask(question=payload.question, confirm_normalized=payload.confirm_normalized)
