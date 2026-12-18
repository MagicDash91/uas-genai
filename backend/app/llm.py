"""Claude access for the whole app: plain text (ask) and schema-validated JSON (ask_json).

Token usage is collected per request through a context variable, so the UI can show what a
question or an evaluation run cost.
"""
import contextvars
import threading
from functools import lru_cache
from typing import TypeVar

import anthropic
from langsmith import traceable
from pydantic import BaseModel

from . import config

T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------- usage meter
class UsageMeter:
    def __init__(self, parent: "UsageMeter | None" = None):
        self._lock = threading.Lock()
        self.by_model: dict[str, dict] = {}
        self.parent = parent  # usage also rolls up to the enclosing meter (e.g. a whole evaluation run)

    def add(self, model: str, usage) -> None:
        if self.parent is not None:
            self.parent.add(model, usage)
        with self._lock:
            m = self.by_model.setdefault(model, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
            m["calls"] += 1
            m["input_tokens"] += (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0) \
                + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
            m["output_tokens"] += usage.output_tokens or 0

    def summary(self) -> dict:
        with self._lock:
            out, total = {}, 0.0
            for model, m in self.by_model.items():
                pin, pout = config.PRICES.get(model, (0.0, 0.0))
                cost = m["input_tokens"] / 1e6 * pin + m["output_tokens"] / 1e6 * pout
                out[model] = {**m, "cost_usd": round(cost, 5)}
                total += cost
            return {"models": out, "total_cost_usd": round(total, 5)}


_meter: contextvars.ContextVar[UsageMeter | None] = contextvars.ContextVar("usage_meter", default=None)


def start_meter() -> UsageMeter:
    m = UsageMeter(parent=_meter.get())
    _meter.set(m)
    return m


def use_meter(m: UsageMeter | None) -> None:
    """Attach an existing meter in another thread (context vars are per thread)."""
    _meter.set(m)


def _record(model: str, usage) -> None:
    m = _meter.get()
    if m is not None and usage is not None:
        m.add(model, usage)


# ---------------------------------------------------------------- calls
@lru_cache(maxsize=1)
def get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY or None, max_retries=3, timeout=180)


REFUSED = "The model declined to answer this request."


# ---------------------------------------------------------------- LangSmith tracing
# The installed langsmith (0.1.x) has no wrap_anthropic, so each Claude call is a traced "llm" run: inputs are
# shown as chat messages, outputs carry the text and usage_metadata (LangSmith computes tokens and cost from it).
def _trace_inputs(inputs: dict) -> dict:
    kw = inputs.get("kwargs") or {}
    msgs = ([{"role": "system", "content": kw["system"]}] if kw.get("system") else []) + list(kw.get("messages", []))
    out = {"messages": msgs, "model": kw.get("model"), "effort": (kw.get("output_config") or {}).get("effort")}
    if kw.get("output_format") is not None:
        out["output_schema"] = getattr(kw["output_format"], "__name__", str(kw["output_format"]))
    return out


def _trace_outputs(response) -> dict:
    u = getattr(response, "usage", None)
    text = "".join(getattr(b, "text", "") for b in getattr(response, "content", []) if getattr(b, "type", "") == "text")
    inp = ((getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
           + (getattr(u, "cache_creation_input_tokens", 0) or 0)) if u else 0
    out = (getattr(u, "output_tokens", 0) or 0) if u else 0
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "stop_reason": getattr(response, "stop_reason", None),
            "usage_metadata": {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}}


@traceable(run_type="llm", name="Claude", process_inputs=_trace_inputs, process_outputs=_trace_outputs)
def _call(kwargs: dict, parse: bool = False):
    messages = get_client().messages
    return messages.parse(**kwargs) if parse else messages.create(**kwargs)


def _meta(model: str) -> dict:
    return {"metadata": {"ls_provider": "anthropic", "ls_model_name": model, "ls_model_type": "chat"}}


def ask(prompt: str, effort: str = "medium", system: str | None = None, model: str | None = None) -> str:
    """Return the text of Claude's reply (thinking blocks are skipped)."""
    model = model or config.LLM_MODEL
    kwargs = dict(model=model, max_tokens=16000, output_config={"effort": effort},
                  messages=[{"role": "user", "content": prompt}])
    if system:
        kwargs["system"] = system
    response = _call(kwargs, langsmith_extra=_meta(model))
    _record(model, response.usage)
    if response.stop_reason == "refusal":
        return REFUSED
    return "".join(b.text for b in response.content if b.type == "text").strip()


def ask_json(prompt: str, schema: type[T], effort: str = "low", system: str | None = None,
             model: str | None = None) -> T:
    """Structured output: the reply is validated against the Pydantic schema."""
    model = model or config.LLM_MODEL
    kwargs = dict(model=model, max_tokens=16000, output_config={"effort": effort},
                  messages=[{"role": "user", "content": prompt}], output_format=schema)
    if system:
        kwargs["system"] = system
    response = _call(kwargs, parse=True, langsmith_extra=_meta(model))
    _record(model, response.usage)
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(REFUSED)
    return response.parsed_output


@lru_cache(maxsize=1)
def get_embeddings():
    # Runs locally (no API key, no cost); multilingual so Indonesian questions match English documents.
    from langchain_huggingface import HuggingFaceEmbeddings

    return HuggingFaceEmbeddings(model_name=config.EMBEDDING_MODEL)
