"""Checks what a model wrote against what was asked for: a JSON schema, or the arguments of a tool.

Providers promise valid output to different degrees, and some do not promise it at all. An answer
that breaks the schema counts as a failure here, so the next provider is asked.
"""
import json
import re

from jsonschema import Draft202012Validator, SchemaError, validators
from referencing import Registry

from .providers import ProviderError

MAX_SCHEMA_BYTES, MAX_DEPTH, MAX_STEPS = 64_000, 25, 20_000
FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


class BadSchema(ValueError):
    pass


def _depth(value, level=0):
    if level > MAX_DEPTH:
        raise BadSchema(f"the schema is nested deeper than {MAX_DEPTH} levels")
    for child in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        _depth(child, level + 1)


def compile_schema(schema):
    """Schemas come from strangers, so three things that could hurt the server are switched off:
    regular expressions (a bad one can run for hours), fetching a $ref from the web, and small
    schemas that refer to themselves until they are huge."""
    if "patternProperties" in (raw := json.dumps(schema)):
        raise BadSchema("patternProperties is not supported")
    if len(raw) > MAX_SCHEMA_BYTES:
        raise BadSchema(f"the schema is larger than {MAX_SCHEMA_BYTES // 1000} kB")
    _depth(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as e:
        raise BadSchema(f"not a valid JSON schema: {e.message[:200]}") from e

    def problem_in(value):
        steps = 0
        follow = Draft202012Validator.VALIDATORS["$ref"]

        def counted(validator, ref, instance, sub_schema):
            nonlocal steps
            steps += 1
            if steps > MAX_STEPS:
                raise BadSchema("the schema refers to itself too often")
            yield from follow(validator, ref, instance, sub_schema)
        nothing = lambda *_: ()
        limited = validators.extend(Draft202012Validator, {
            "$ref": counted, "pattern": nothing})
        try:
            error = next(limited(schema, registry=Registry()).iter_errors(value), None)
        except (BadSchema, RecursionError):
            return "it could not be checked"
        except Exception as e:  # a $ref that leads nowhere
            return f"the schema could not be used: {type(e).__name__}"
        if error:
            where = ".".join(str(p) for p in error.absolute_path)
            return f"{where or 'answer'}: {error.message[:160]}"
    return problem_in


def read_json(text):
    """Models like to wrap JSON in a code block or a sentence. That is easy to undo, so it is not a failure."""
    found = FENCE.match(text)
    text = found.group(1) if found else text.strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise
        return json.loads(text[start:end + 1])


class Checker:
    def __init__(self, tools=None, tool_choice=None, response_format=None):
        self.arguments = {}
        for t in tools or ():
            f = t["function"]
            self.arguments[f["name"]] = compile_schema(f["parameters"]) if f.get("parameters") else lambda _: None
        self.must_call = tool_choice == "required" or isinstance(tool_choice, dict)
        self.only = tool_choice["function"]["name"] if isinstance(tool_choice, dict) else None
        if self.only and self.only not in self.arguments:
            raise BadSchema(f"tool_choice names {self.only}, which is not in tools")
        kind = (response_format or {}).get("type")
        self.json = kind in ("json_object", "json_schema")
        self.schema = compile_schema(response_format["json_schema"]["schema"]) if kind == "json_schema" else None

    @property
    def needed(self):
        return bool(self.arguments or self.json)

    def check(self, answer):
        """Raises if the answer cannot be used. Harmless wrapping around JSON is removed."""
        def broken(why):
            return ProviderError("broken_output", why, healthy=True, usage=(answer.tokens_in, answer.tokens_out))

        if answer.finish == "content_filter":
            return answer
        for call in answer.tool_calls:
            if call["name"] not in self.arguments or (self.only and call["name"] != self.only):
                raise broken(f"called {call['name'][:80]}, which is not allowed")
            try:
                arguments = json.loads(call["arguments"] or "{}")
            except ValueError:
                raise broken(f"the arguments of {call['name']} are not valid JSON")
            if not isinstance(arguments, dict):
                raise broken(f"the arguments of {call['name']} are not an object")
            if why := self.arguments[call["name"]](arguments):
                raise broken(f"{call['name']}: {why}")
            call["arguments"] = json.dumps(arguments, ensure_ascii=False)
        if self.must_call and not answer.tool_calls:
            raise broken("did not call a tool")
        if self.json and not answer.tool_calls:
            try:
                value = read_json(answer.text)
            except ValueError:
                raise broken("the answer is not valid JSON")
            why = self.schema(value) if self.schema else None if isinstance(value, dict) else "the answer is not an object"
            if why:
                raise broken(why)
            answer.text = json.dumps(value, ensure_ascii=False)
        return answer
