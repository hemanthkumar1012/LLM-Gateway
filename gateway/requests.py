"""The part of the OpenAI chat format that the gateway accepts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "user", "assistant"]
    content: str

    @field_validator("content", mode="before")
    @classmethod
    def join_text_parts(cls, v):
        if isinstance(v, list) and all(isinstance(p, dict) and p.get("type") == "text" for p in v):
            return "".join(p.get("text", "") for p in v)
        return v


class ChatRequest(BaseModel):
    # Unknown fields are refused. Quietly dropping `tools` would give wrong answers.
    model_config = ConfigDict(extra="forbid")
    model: str
    messages: list[Message] = Field(min_length=1)
    max_tokens: int | None = Field(None, ge=1, le=65536)
    max_completion_tokens: int | None = Field(None, ge=1, le=65536)
    temperature: float | None = Field(None, ge=0, le=2)
    top_p: float | None = Field(None, gt=0, le=1)
    stop: str | list[str] | None = None
    stream: bool = False
    stream_options: dict | None = None
    user: str | None = None

    @model_validator(mode="after")
    def needs_a_turn(self):
        if all(m.role == "system" for m in self.messages):
            raise ValueError("at least one user message is needed")
        return self
