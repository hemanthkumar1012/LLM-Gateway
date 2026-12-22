"""The part of the OpenAI chat format that the gateway accepts."""
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

FunctionName = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$")]


class Strict(BaseModel):
    # Unknown fields are refused. Quietly dropping one could give wrong answers.
    model_config = ConfigDict(extra="forbid")


class CalledFunction(Strict):
    name: FunctionName
    arguments: str = "{}"

    @field_validator("arguments")
    @classmethod
    def is_an_object(cls, v):
        try:
            if isinstance(json.loads(v or "{}"), dict):
                return v or "{}"
        except ValueError:
            pass
        raise ValueError("must be a JSON object, written as text")


class ToolCall(Strict):
    id: str = Field(min_length=1, max_length=200)
    type: Literal["function"] = "function"
    function: CalledFunction


class Message(Strict):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None

    @field_validator("content", mode="before")
    @classmethod
    def join_text_parts(cls, v):
        if isinstance(v, list) and all(isinstance(p, dict) and p.get("type") == "text" for p in v):
            return "".join(p.get("text", "") for p in v)
        return "" if v is None else v

    @model_validator(mode="after")
    def fits_its_role(self):
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only an assistant message can have tool_calls")
        if (self.role == "tool") != bool(self.tool_call_id):
            raise ValueError("a tool message needs a tool_call_id, and other messages cannot have one")
        if "content" not in self.model_fields_set and not self.tool_calls:
            raise ValueError("content is missing")
        return self


class Function(Strict):
    name: FunctionName
    description: str = ""
    parameters: dict | None = None
    strict: bool | None = None


class Tool(Strict):
    type: Literal["function"]
    function: Function


class FunctionChoice(Strict):
    class Name(Strict):
        name: FunctionName
    type: Literal["function"]
    function: Name


class JsonSchema(Strict):
    name: FunctionName
    description: str | None = None
    schema_: dict = Field(alias="schema")
    strict: bool | None = None


class ResponseFormat(Strict):
    type: Literal["text", "json_object", "json_schema"]
    json_schema: JsonSchema | None = None

    @model_validator(mode="after")
    def has_a_schema(self):
        if (self.type == "json_schema") != bool(self.json_schema):
            raise ValueError("json_schema is needed for this type, and only for this type")
        return self


class ChatRequest(Strict):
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
    tools: list[Tool] | None = Field(None, max_length=64)
    tool_choice: Literal["auto", "none", "required"] | FunctionChoice | None = None
    parallel_tool_calls: bool | None = None
    response_format: ResponseFormat | None = None

    @model_validator(mode="after")
    def makes_sense(self):
        if all(m.role == "system" for m in self.messages):
            raise ValueError("at least one user message is needed")
        open_calls = set()
        for m in self.messages:
            if m.role == "tool":
                if m.tool_call_id not in open_calls:
                    raise ValueError(f"no tool call with the id {m.tool_call_id} is waiting for a result")
                open_calls.remove(m.tool_call_id)
            elif open_calls:
                raise ValueError(f"the tool call {min(open_calls)} has no result")
            else:
                open_calls = {c.id for c in m.tool_calls or ()}
        if open_calls:
            raise ValueError(f"the tool call {min(open_calls)} has no result")
        names = [t.function.name for t in self.tools or ()]
        if len(set(names)) < len(names):
            raise ValueError("two tools have the same name")
        if self.tool_choice not in (None, "none", "auto") and not names:
            raise ValueError("tool_choice needs tools")
        return self

    def shape(self):
        """What the answer must look like, as plain dictionaries. Empty for ordinary text."""
        found = {}
        if self.tools and self.tool_choice != "none":
            found["tools"] = [t.model_dump(exclude_none=True) for t in self.tools]
            if self.tool_choice not in (None, "auto"):
                found["tool_choice"] = self.tool_choice if isinstance(self.tool_choice, str) else self.tool_choice.model_dump()
            if self.parallel_tool_calls is not None:
                found["parallel_tool_calls"] = self.parallel_tool_calls
        if self.response_format and self.response_format.type != "text":
            found["response_format"] = self.response_format.model_dump(by_alias=True, exclude_none=True)
        return found
