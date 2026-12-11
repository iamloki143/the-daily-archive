"""Pydantic request models (response shapes are plain dicts for backwards compatibility)."""
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=4000)
    section: str = Field(default="All News", max_length=80)
    article_id: Optional[int] = Field(default=None, ge=1)
    conversation_id: Optional[int] = Field(default=None, ge=1)
    retry: bool = False   # re-answer the last unanswered user message instead of adding a new one

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        return value.strip()

    @field_validator("section")
    @classmethod
    def strip_section(cls, value: str) -> str:
        return value.strip() or "All News"


class ExplainRequest(BaseModel):
    regenerate: bool = False


class TopicCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: str = Field(default="Other", max_length=40)
    aliases: list[str] = Field(default_factory=list, max_length=10)   # optional extra names (e.g. "Man Utd")

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a topic between 1 and 120 characters.")
        return value

    @field_validator("aliases")
    @classmethod
    def clean_aliases(cls, value: list[str]) -> list[str]:
        cleaned = [a.strip() for a in value if isinstance(a, str) and 2 <= len(a.strip()) <= 80]
        return list(dict.fromkeys(cleaned))

    @field_validator("type")
    @classmethod
    def clean_type(cls, value: str) -> str:
        return value.strip()[:40] or "Other"
