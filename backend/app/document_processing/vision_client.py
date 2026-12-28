"""Vision AI page reader (OpenAI-compatible SSE streaming + Ollama native API).

When a Vision model is unconfigured or unavailable, ScoreOS falls back
automatically to embedded text extraction for PDF/Office/spreadsheet files.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json as _json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from PIL import Image

from app.ai.providers.capabilities import (
    is_image_unsupported_error,
    mark_model_image_capability,
)
from app.document_processing.chunking.sanitizer import (
    has_live_repetition_loop,
    sanitize_page_text,
)

logger = logging.getLogger(__name__)


@dataclass
class VisionPageResult:
    text: str
    engine: str
    warning: str | None = None
    confidence: float | None = None
    image_unsupported: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_estimated: bool = True


_TRANSCRIPTION_PROMPT = (
    "You are reading an academic document, notebook, or exam question paper page.\n"
    "Produce a complete, faithful Markdown interpretation of EVERYTHING printed or written on this page:\n"
    "- Transcribe all visible headers (institution, course/subject, exam type like Mid-Sem/End-Sem, date/session, "
    "time allowed, max/total marks, choice rules such as 'Solve Any Three' or 'OR'), instructions, headings, "
    "definitions, numbered questions, sub-parts (a), (b), (i), (ii), and examples verbatim.\n"
    "- Preserve EVERY question number, sub-part label, and mark value exactly as shown (e.g. `[5]`, `(2+3)`, "
    "`5(CO1/L2)`, or table `Marks` column). NEVER repeat a parent question's total mark onto each sub-part.\n"
    "- Write every mathematical equation, logic/operator symbol, or expression cleanly using LaTeX "
    "($...$ inline, $$...$$ display). Do NOT write escaped `\\*` inside bold text; use LaTeX `\\cdot` or `\\times`.\n"
    "- Convert tables (including question-paper tables) into clean Markdown tables without `&nbsp;` or HTML entities.\n"
    "- Keep faint handwritten margin notes tagged `*(handwritten note: ...)*` so they stay separate from printed questions.\n"
    "- ONLY write a **Figure / Diagram:** block if an actual graphic, plot, graph, chart, diagram, chemical structure, map, circuit, or figure is visually drawn "
    "on this page — describe its labels, axes, arrows, and key takeaways. NEVER invent a diagram just because the text asks for one.\n"
    "- Output clean Markdown only (no conversational intro or outro). Mark illegible text as [illegible]."
)


def _encode_image_for_vision(image_path: Path, max_dim: int = 1280, quality: int = 82) -> tuple[str, str]:
    """Returns ``(mime_type, base64_data)`` — skips re-encoding pre-sized JPEGs."""
    suffix = image_path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        raw = image_path.read_bytes()
        try:
            with Image.open(io.BytesIO(raw)) as img:
                w, h = img.size
            if max(w, h) <= max_dim:
                return "image/jpeg", base64.b64encode(raw).decode("ascii")
        except Exception:
            pass
    with Image.open(image_path) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=False)
        return "image/jpeg", base64.b64encode(buf.getvalue()).decode("ascii")


def _ollama_chat_endpoint(base_url: str) -> str:
    clean = base_url.rstrip("/")
    for suffix in ("/v1/chat/completions", "/api/chat", "/v1"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
            break
    return f"{clean}/api/chat"


def _is_ollama_endpoint(base_url: str, provider_type: str | None) -> bool:
    if (provider_type or "").lower() == "ollama":
        return True
    return ":11434" in base_url


_TRANSIENT_HTTP_STATUSES = (429, 502, 503, 504, 520, 522, 524)

_HTTP_STATUS_LABELS: dict[int, str] = {
    429: "Rate-limited by provider (HTTP 429)",
    502: "Upstream gateway error (HTTP 502 Bad Gateway)",
    503: "Provider temporarily unavailable (HTTP 503)",
    504: "Upstream gateway timed out (HTTP 504)",
    520: "Upstream proxy connection error (HTTP 520)",
    522: "Upstream proxy connection timed out (HTTP 522)",
    524: "Upstream server timed out behind Cloudflare (HTTP 524)",
}


def _format_http_error(status_code: int, raw_text: str) -> str:
    """Turns raw HTML proxy/Cloudflare error pages into concise user-friendly messages."""
    stripped = (raw_text or "").strip()
    lower = stripped.lower()
    is_html = (
        lower.startswith("<!doctype html")
        or lower.startswith("<html")
        or "<html" in lower[:200]
        or "<body" in lower[:400]
    )
    if is_html:
        return _HTTP_STATUS_LABELS.get(status_code, f"Upstream server returned HTTP {status_code}.")
    label = _HTTP_STATUS_LABELS.get(status_code)
    snippet = stripped[:240]
    if label and not snippet:
        return label
    if label:
        return f"{label}: {snippet}"
    return f"Vision AI returned HTTP {status_code}: {snippet}"


def _parse_non_stream_response(
    data: dict,
    *,
    use_ollama: bool,
    model: str,
) -> tuple[str, str | None]:
    content = ""
    has_reasoning = False
    if use_ollama:
        msg = data.get("message") or {}
        content = str(msg.get("content") or "").strip()
        has_reasoning = bool(msg.get("thinking") or msg.get("reasoning"))
        done_reason = data.get("done_reason")
        if not content and has_reasoning:
            return (
                "",
                f"Model '{model}' stopped ({done_reason or 'empty'}) while thinking with empty content. "
                "Use a non-thinking instruct vision model (e.g. qwen3-vl:4b-instruct) for faster output.",
            )
        return content, None if content else "Vision AI returned empty text for this page."

    choices = data.get("choices") or []
    if choices:
        msg = choices[0].get("message") or {}
        raw = msg.get("content", "")
        if isinstance(raw, list):
            content = "\n".join(str(p.get("text", "")) for p in raw if isinstance(p, dict)).strip()
        else:
            content = str(raw or "").strip()
        has_reasoning = bool(msg.get("reasoning_content") or msg.get("reasoning"))
        if not content and has_reasoning:
            return (
                "",
                f"Model '{model}' returned thinking output without final content. "
                "Use a non-thinking instruct vision model for direct page transcription.",
            )
        return content, None if content else "Vision AI returned empty text for this page."
    return "", "Vision AI returned empty text for this page."


def _sleep_cancellable(seconds: float, cancel_event: object = None) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cancel_event is not None and cancel_event.is_set():  # type: ignore[union-attr]
            return True
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))
    return bool(cancel_event is not None and cancel_event.is_set())  # type: ignore[union-attr]


def _read_sse_stream(
    resp: httpx.Response,
    *,
    model: str,
    cancel_event: object = None,
) -> tuple[str, str | None, bool]:
    content_parts: list[str] = []
    has_reasoning = False
    loop_aborted = False
    total_len = 0
    usage_info: dict[str, int] = {}
    for line in resp.iter_lines():
        if cancel_event is not None and cancel_event.is_set():  # type: ignore[union-attr]
            return "", "Stopped by user", False, usage_info
        if not line or not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if not data_str or data_str == "[DONE]":
            if data_str == "[DONE]":
                break
            continue
        try:
            obj = _json.loads(data_str)
        except Exception:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
            u = obj["usage"]
            usage_info["input_tokens"] = int(u.get("prompt_tokens") or 0)
            usage_info["output_tokens"] = int(u.get("completion_tokens") or 0)
        if isinstance(obj, dict) and obj.get("error"):
            err = obj["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            return "", f"Vision AI stream error: {msg}", False, usage_info
        choices = obj.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or choices[0].get("message") or {}
        if delta.get("reasoning_content") or delta.get("reasoning"):
            has_reasoning = True
        raw = delta.get("content")
        chunk_str = ""
        if isinstance(raw, list):
            for part in raw:
                if isinstance(part, dict) and part.get("text"):
                    chunk_str += str(part["text"])
        elif raw:
            chunk_str = str(raw)
        if chunk_str:
            content_parts.append(chunk_str)
            total_len += len(chunk_str)
            # Check tail every ~250 chars so infinite &nbsp; / repetition loops abort immediately!
            if total_len >= 200 and (total_len % 250 < len(chunk_str) or "&nbsp;" in chunk_str):
                if has_live_repetition_loop("".join(content_parts[-60:])):
                    loop_aborted = True
                    break

    raw_content = "".join(content_parts).strip()
    content = sanitize_page_text(raw_content)
    if loop_aborted:
        return (
            content,
            f"Stopped repetition loop from '{model}' early (e.g. repeated &nbsp; / junk tokens).",
            True,
            usage_info,
        )
    if not content and has_reasoning:
        return (
            "",
            f"Model '{model}' returned thinking output without final content. "
            "Use a non-thinking instruct vision model for direct page transcription.",
            False,
            usage_info,
        )
    return content, None if content else "Vision AI returned empty text for this page.", False, usage_info


def transcribe_page_with_vision(
    image_path: Path,
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    timeout_seconds: int = 300,
    provider_type: str | None = None,
    cancel_event: object = None,
    http_client: httpx.Client | None = None,
) -> VisionPageResult:
    """Reads a page image with Vision AI without an artificial output token cap."""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        mime_type, b64 = _encode_image_for_vision(image_path)
    except Exception as exc:
        return VisionPageResult(
            text="",
            engine=f"vision:{model}",
            warning=f"Could not prepare page image for Vision AI: {exc}",
        )

    use_ollama = _is_ollama_endpoint(base_url, provider_type)
    if use_ollama:
        endpoint = _ollama_chat_endpoint(base_url)
        payload: dict = {
            "model": model,
            "stream": False,
            "options": {
                "temperature": 0.0,
                "num_predict": -1,
                "num_ctx": 8192,
            },
            "messages": [
                {
                    "role": "user",
                    "content": _TRANSCRIPTION_PROMPT,
                    "images": [b64],
                }
            ],
        }
    else:
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"
        payload = {
            "model": model,
            "temperature": 0.0,
            "stream": True,
            "reasoning_effort": "none",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": _TRANSCRIPTION_PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                        },
                    ],
                }
            ],
        }

    use_stream = not use_ollama
    per_attempt_read = min(float(timeout_seconds), 60.0) if use_stream else float(timeout_seconds)
    client_timeout = httpx.Timeout(timeout_seconds, connect=25.0, read=per_attempt_read)
    deadline = time.monotonic() + float(timeout_seconds)
    max_attempts = 4 if use_stream else 3
    last_warning: str | None = None

    owns_client = http_client is None
    cm = contextlib.nullcontext(http_client) if http_client is not None else httpx.Client(timeout=client_timeout)
    with cm as client:
        for attempt in range(1, max_attempts + 1):
            if cancel_event is not None and cancel_event.is_set():  # type: ignore[union-attr]
                return VisionPageResult(text="", engine=f"vision:{model}", warning="Stopped by user")
            if attempt > 1 and time.monotonic() >= deadline:
                break
            try:
                if use_stream:
                    stream_kwargs: dict = {"headers": headers, "json": payload}
                    if not owns_client:
                        stream_kwargs["timeout"] = client_timeout
                    with client.stream("POST", endpoint, **stream_kwargs) as resp:
                        if resp.status_code >= 400:
                            raw_err = resp.read().decode("utf-8", errors="replace")
                            low_err = raw_err.lower()
                            if (
                                resp.status_code in (400, 422)
                                and "reasoning_effort" in payload
                                and any(t in low_err for t in ("reasoning", "unknown", "unrecognized", "extra"))
                            ):
                                payload.pop("reasoning_effort", None)
                                continue
                            if resp.status_code == 400 and "stream" in low_err and payload.get("stream"):
                                payload["stream"] = False
                                use_stream = False
                                continue
                            if is_image_unsupported_error(resp.status_code, raw_err):
                                reason = f"Provider rejected image input (HTTP {resp.status_code})"
                                mark_model_image_capability(
                                    base_url, model, capable=False, reason=reason, source="runtime"
                                )
                                return VisionPageResult(
                                    text="",
                                    engine=f"vision:{model}",
                                    warning=_format_http_error(resp.status_code, raw_err),
                                    image_unsupported=True,
                                )
                            last_warning = _format_http_error(resp.status_code, raw_err)
                            if (
                                resp.status_code in _TRANSIENT_HTTP_STATUSES
                                and attempt < max_attempts
                                and time.monotonic() + 2.0 < deadline
                            ):
                                wait_s = min(0.7 * attempt, max(0.3, deadline - time.monotonic() - 1.0))
                                if _sleep_cancellable(wait_s, cancel_event):
                                    return VisionPageResult(text="", engine=f"vision:{model}", warning="Stopped by user")
                                continue
                            return VisionPageResult(text="", engine=f"vision:{model}", warning=last_warning)

                        ctype = (resp.headers.get("content-type") or "").lower()
                        loop_aborted = False
                        v_usage: dict[str, int] = {}
                        if "text/event-stream" in ctype or "ndjson" in ctype:
                            content, warning_msg, loop_aborted, v_usage = _read_sse_stream(
                                resp, model=model, cancel_event=cancel_event
                            )
                        else:
                            raw_body = resp.read().decode("utf-8", errors="replace")
                            if raw_body.lstrip().startswith("data:"):
                                content, warning_msg, loop_aborted, v_usage = _read_sse_stream(
                                    httpx.Response(200, content=raw_body.encode("utf-8")),
                                    model=model,
                                    cancel_event=cancel_event,
                                )
                            else:
                                parsed_json = _json.loads(raw_body)
                                if isinstance(parsed_json.get("usage"), dict):
                                    v_usage["input_tokens"] = int(parsed_json["usage"].get("prompt_tokens") or 0)
                                    v_usage["output_tokens"] = int(parsed_json["usage"].get("completion_tokens") or 0)
                                content, warning_msg = _parse_non_stream_response(
                                    parsed_json, use_ollama=False, model=model
                                )
                                content = sanitize_page_text(content)
                        # If a repetition loop killed the page very early (< 120 chars), retry once cleanly
                        if loop_aborted and len(content) < 120 and attempt < 2:
                            logger.warning(
                                "Vision repetition loop detected early on %s; retrying once cleanly.",
                                image_path.name,
                            )
                            payload["temperature"] = 0.1
                            if _sleep_cancellable(0.5, cancel_event):
                                return VisionPageResult(text="", engine=f"vision:{model}", warning="Stopped by user")
                            continue
                        has_exact_v = bool(v_usage.get("input_tokens") or v_usage.get("output_tokens"))
                        return VisionPageResult(
                            text=content,
                            engine=f"vision:{model}",
                            warning=warning_msg,
                            input_tokens=v_usage.get("input_tokens") or (max(1, round(len(_TRANSCRIPTION_PROMPT) / 4)) + 400),
                            output_tokens=v_usage.get("output_tokens") or max(0, round(len(content) / 4)),
                            tokens_estimated=not has_exact_v,
                        )
                else:
                    post_kwargs: dict = {"headers": headers, "json": payload}
                    if not owns_client:
                        post_kwargs["timeout"] = client_timeout
                    resp = client.post(endpoint, **post_kwargs)
                    if resp.status_code >= 400:
                        if (
                            resp.status_code in (400, 422)
                            and "reasoning_effort" in payload
                            and any(t in resp.text.lower() for t in ("reasoning", "unknown", "unrecognized", "extra"))
                        ):
                            payload.pop("reasoning_effort", None)
                            continue
                        if is_image_unsupported_error(resp.status_code, resp.text):
                            reason = f"Provider rejected image input (HTTP {resp.status_code})"
                            mark_model_image_capability(
                                base_url, model, capable=False, reason=reason, source="runtime"
                            )
                            return VisionPageResult(
                                text="",
                                engine=f"vision:{model}",
                                warning=_format_http_error(resp.status_code, resp.text),
                                image_unsupported=True,
                            )
                        last_warning = _format_http_error(resp.status_code, resp.text)
                        if resp.status_code in _TRANSIENT_HTTP_STATUSES and not use_ollama and attempt < max_attempts:
                            if _sleep_cancellable(0.7 * attempt, cancel_event):
                                return VisionPageResult(text="", engine=f"vision:{model}", warning="Stopped by user")
                            continue
                        return VisionPageResult(text="", engine=f"vision:{model}", warning=last_warning)
                    resp_json = resp.json()
                    content, warning_msg = _parse_non_stream_response(resp_json, use_ollama=use_ollama, model=model)
                    content = sanitize_page_text(content)
                    if use_ollama:
                        inp_v = int(resp_json.get("prompt_eval_count") or 0)
                        out_v = int(resp_json.get("eval_count") or 0)
                    else:
                        u_obj = resp_json.get("usage") if isinstance(resp_json.get("usage"), dict) else {}
                        inp_v = int(u_obj.get("prompt_tokens") or 0)
                        out_v = int(u_obj.get("completion_tokens") or 0)
                    has_exact_v = bool(inp_v or out_v)
                    return VisionPageResult(
                        text=content,
                        engine=f"vision:{model}",
                        warning=warning_msg,
                        input_tokens=inp_v or (max(1, round(len(_TRANSCRIPTION_PROMPT) / 4)) + 400),
                        output_tokens=out_v or max(0, round(len(content) / 4)),
                        tokens_estimated=not has_exact_v,
                    )
            except (httpx.RemoteProtocolError, httpx.ReadError, httpx.ConnectError) as exc:
                detail = str(exc).strip() or type(exc).__name__
                last_warning = f"Vision AI connection dropped: {detail}"
                if not use_ollama and attempt < max_attempts:
                    if _sleep_cancellable(0.7 * attempt, cancel_event):
                        return VisionPageResult(text="", engine=f"vision:{model}", warning="Stopped by user")
                    continue
                break
            except httpx.TimeoutException:
                last_warning = f"Vision AI timed out after {timeout_seconds}s."
                if not use_ollama and attempt < max_attempts and time.monotonic() + 2.0 < deadline:
                    if _sleep_cancellable(0.7 * attempt, cancel_event):
                        return VisionPageResult(text="", engine=f"vision:{model}", warning="Stopped by user")
                    continue
                break
            except Exception as exc:
                detail = str(exc).strip() or type(exc).__name__
                return VisionPageResult(text="", engine=f"vision:{model}", warning=f"Vision AI failed: {detail}")

    return VisionPageResult(
        text="",
        engine=f"vision:{model}",
        warning=last_warning or "Vision AI failed to read this page.",
    )
