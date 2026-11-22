"""Local HTTP API for grammar suggestions."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from grammerli.edits import extract_edits
from grammerli.llm import DEFAULT_MODEL, LLMError, correct_text, list_models

app = FastAPI(title="grammerli")


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    model: str = Field(default=DEFAULT_MODEL, min_length=1, pattern=r"^\S+$")


class BrowserEdit(BaseModel):
    """Replace [start, end) in the submitted text, measured in UTF-16 code units."""

    start: int
    end: int
    original: str
    replacement: str


class CheckResponse(BaseModel):
    edits: list[BrowserEdit]


class ModelsResponse(BaseModel):
    default_model: str
    models: list[str]


@app.exception_handler(LLMError)
async def ollama_unavailable(request: Request, exc: LLMError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/models")
def models() -> ModelsResponse:
    return ModelsResponse(default_model=DEFAULT_MODEL, models=list_models())


@app.post("/check")
def check(request: CheckRequest) -> CheckResponse:
    corrected = correct_text(request.text, request.model)
    if corrected == request.text:
        return CheckResponse(edits=[])

    # JavaScript counts characters outside the BMP as two UTF-16 code units.
    offsets = [0]
    for char in request.text:
        offsets.append(offsets[-1] + (2 if ord(char) > 0xFFFF else 1))

    return CheckResponse(edits=[
        BrowserEdit(start=offsets[e.start], end=offsets[e.end],
                    original=e.original, replacement=e.replacement)
        for e in extract_edits(request.text, corrected)
    ])
