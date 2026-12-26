from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator
CONTRACT = "agent-search/1"
class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contract: str
    account: Any = None
    @field_validator("contract")
    @classmethod
    def valid_contract(cls, value):
        if value != CONTRACT: raise ValueError("Unsupported contract")
        return value
class FindRequest(Request):
    query: str
    role: str | None
    freshness: dict[str, int] | None
    source: dict[str, str] | None = None
class InspectRequest(Request): url: str; query: str
class OpenRequest(Request): url: str; slice_id: str
class Result(BaseModel):
    url: str; title: str; date: str | None
    trust: float = Field(ge=0, le=1); why: str = Field(max_length=300)
class FindReply(BaseModel): results: list[Result] = Field(max_length=10)
class SliceOutline(BaseModel): slice_id: str; kind: str; title: str; tokens: int
class InspectReply(BaseModel): outline: list[SliceOutline]; warnings: list[str]
class OpenReply(BaseModel): slice_id: str; kind: str; content: str; date: str | None; warnings: list[str]
