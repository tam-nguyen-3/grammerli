"""Local HTTP API for grammar suggestions."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from grammerli.gector_engine import GectorChecker
from grammerli.edits import extract_edits, utf16_offsets
from grammerli.languagetool import Issue, LanguageToolError, quick_check
from grammerli.llm import DEFAULT_MODEL, LLMError, correct_text, is_grmr, list_models, rewrite_text


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = os.getenv("GRAMMERLI_QUICK_ENGINE", "gector")
    if engine not in {"gector", "languagetool"}:
        raise ValueError("GRAMMERLI_QUICK_ENGINE must be gector or languagetool")
    app.state.quick_engine = engine
    app.state.gector = GectorChecker()
    async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
        app.state.languagetool = client
        yield


app = FastAPI(title="grammerli", lifespan=lifespan)


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    model: str = Field(default=DEFAULT_MODEL, min_length=1, pattern=r"^\S+$")


class QuickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    known_names: list[str] = Field(default_factory=list)


class QuickResponse(BaseModel):
    issues: list[Issue]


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
def models(task: Literal["rewrite"] | None = None) -> ModelsResponse:
    tags = list_models()
    if task == "rewrite":
        tags = [tag for tag in tags if not is_grmr(tag)]
    return ModelsResponse(default_model=DEFAULT_MODEL, models=tags)


@app.post("/check")
def check(request: CheckRequest) -> CheckResponse:
    return _browser_edits(request.text, correct_text(request.text, request.model))


@app.post("/check/quick")
async def check_quick(body: QuickRequest, request: Request) -> QuickResponse:
    if request.app.state.quick_engine == "gector":
        try:
            issues = await run_in_threadpool(request.app.state.gector.check, body.text)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=503, detail=f"GECToR unavailable. Start with --group gector and check the model assets. {exc}") from exc
        return QuickResponse(issues=issues)
    try:
        issues = await quick_check(request.app.state.languagetool, body.text, body.known_names)
    except LanguageToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return QuickResponse(issues=issues)


@app.post("/rewrite")
def rewrite(request: CheckRequest) -> CheckResponse:
    if is_grmr(request.model):
        raise HTTPException(status_code=422, detail="Use POST /check for GRMR proofreading models.")
    return _browser_edits(request.text, rewrite_text(request.text, request.model))


def _browser_edits(text: str, corrected: str) -> CheckResponse:
    if corrected == text:
        return CheckResponse(edits=[])

    offsets = utf16_offsets(text)

    return CheckResponse(edits=[
        BrowserEdit(start=offsets[e.start], end=offsets[e.end],
                    original=e.original, replacement=e.replacement)
        for e in extract_edits(text, corrected)
    ])
