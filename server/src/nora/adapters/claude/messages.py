from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any


@dataclass
class FunctionCall:
    name: str
    args: dict[str, Any]
    id: str


@dataclass
class FunctionResponse:
    name: str
    response: dict[str, Any]


@dataclass
class Part:
    text: str | None = None
    function_call: FunctionCall | None = None
    function_response: FunctionResponse | None = None
    # Gemini 3 araç çağrısını geri gönderirken bu imzayı ister.
    thought_signature: bytes | None = None


@dataclass
class Content:
    role: str
    parts: list[Part] = field(default_factory=list)


@dataclass
class FunctionDeclaration:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class Tool:
    function_declarations: list[FunctionDeclaration]


@dataclass
class GenerateContentConfig:
    system_instruction: str = ""
    tools: list[Tool] = field(default_factory=list)
    temperature: float | None = None
    max_output_tokens: int | None = None
    response_mime_type: str | None = None


types = SimpleNamespace(
    Content=Content,
    Part=Part,
    FunctionCall=FunctionCall,
    FunctionResponse=FunctionResponse,
    FunctionDeclaration=FunctionDeclaration,
    Tool=Tool,
    GenerateContentConfig=GenerateContentConfig,
)
