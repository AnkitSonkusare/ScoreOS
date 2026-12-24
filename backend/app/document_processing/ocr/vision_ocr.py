from __future__ import annotations

import base64
import io
import logging
import time
from pathlib import Path

import httpx
from PIL import Image

from app.document_processing.ocr.provider import OCRResult

logger = logging.getLogger(__name__)

_TRANSCRIPTION_PROMPT = (
    "You are reading an academic document or notebook page.\n"
    "Produce a complete, faithful Markdown interpretation of EVERYTHING on this page:\n"
    "- Transcribe all visible printed or handwritten text, headings, definitions, numbered lists, and examples accurately.\n"
    "- Write every mathematical equation or expression cleanly using LaTeX ($...$ inline, $$...$$ display).\n"
    "- Convert tables into clean Markdown tables.\n"
    "- For any diagram, chart, graph, flowchart, circuit, or figure, write a clear structured interpretation "
    "(labels, axes, arrows, relationships, and key takeaways) under a **Figure / Diagram:** block.\n"
    "- Output clean Markdown only (no conversational intro or outro).\n"
    "- Do NOT invent facts not visible on the page; if something is illegible, mark it [illegible]."
)


def _encode_resized_jpeg(image_path: Path, max_dim: int = 1280, quality: int = 82) -> str:
    with Image.open(image_path) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")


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
    """Sleeps up to ``seconds`` returning True early if ``cancel_event`` is set."""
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
) -> tuple[str, str | None]:
    """Reads an OpenAI-compatible SSE stream, keeping proxies like Cloudflare alive past 100s."""
    import json as _json

    content_parts: list[str] = []
    has_reasoning = False
    for line in resp.iter_lines():
        if cancel_event is not None and cancel_event.is_set():  # type: ignore[union-attr]
            return "", "Stopped by user"
        if not line:
            continue
        if not line.startswith("data:"):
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
        if isinstance(obj, dict) and obj.get("error"):
            err = obj["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            return "", f"Vision AI stream error: {msg}"
        choices = obj.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or choices[0].get("message") or {}
        if delta.get("reasoning_content") or delta.get("reasoning"):
            has_reasoning = True
        raw = delta.get("content")
        if isinstance(raw, list):
            for part in raw:
                if isinstance(part, dict) and part.get("text"):
                    content_parts.append(str(part["text"]))
        elif raw:
            content_parts.append(str(raw))

    content = "".join(content_parts).strip()
    if not content and has_reasoning:
        return (
            "",
            f"Model '{model}' returned thinking output without final content. "
            "Use a non-thinking instruct vision model for direct page transcription.",
        )
    return content, None if content else "Vision AI returned empty text for this page."


def transcribe_page_with_vision(
    image_path: Path,
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    timeout_seconds: int = 300,
    provider_type: str | None = None,
    cancel_event: object = None,
) -> OCRResult:
    """Vision page transcription without an artificial output token cap.

    For OpenAI-compatible cloud providers, enables SSE streaming (``stream: true``)
    so slow/reasoning vision models keep Cloudflare/proxy connections alive instead
    of hitting HTTP 524 (~100s origin timeout). Falls back seamlessly if a server
    responds with plain JSON or rejects ``stream: true``.
    For Ollama endpoints, uses native ``/api/chat`` with ``num_predict: -1`` and
    ``num_ctx: 8192``.
    """
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        b64 = _encode_resized_jpeg(image_path)
    except Exception as exc:
        return OCRResult(
            text="",
            confidence=None,
            engine=f"vision:{model}",
            available=True,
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
                "num_predict": -1,  # No output token limit
                "num_ctx": 8192,    # 2x default 4096 while keeping qwen3-vl:4b mostly on 6 GB GPU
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
        # Intentionally omit max_tokens so vision models transcribe complete pages without truncation.
        # Stream SSE chunks so reasoning models keep Cloudflare alive past HTTP 524 (~100s), and set
        # reasoning_effort="none" because page transcription doesn't need slow hidden thinking (~2-3x faster).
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
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                        },
                    ],
                }
            ],
        }

    # For streaming SSE responses, a healthy endpoint sends bytes continuously well within 60s.
    # Capping per-attempt silence at 60s (while keeping the full 300s total page budget) lets us
    # abort stalled upstream proxy sockets fast and retry automatically.
    use_stream = not use_ollama
    per_attempt_read = min(float(timeout_seconds), 60.0) if use_stream else float(timeout_seconds)
    client_timeout = httpx.Timeout(timeout_seconds, connect=25.0, read=per_attempt_read)
    deadline = time.monotonic() + float(timeout_seconds)
    max_attempts = 4 if use_stream else 3
    last_warning: str | None = None

    with httpx.Client(timeout=client_timeout) as client:
        for attempt in range(1, max_attempts + 1):
            if cancel_event is not None and cancel_event.is_set():  # type: ignore[union-attr]
                return OCRResult(
                    text="",
                    confidence=None,
                    engine=f"vision:{model}",
                    available=True,
                    warning="Stopped by user",
                )
            if attempt > 1 and time.monotonic() >= deadline:
                break
            try:
                if use_stream:
                    with client.stream("POST", endpoint, headers=headers, json=payload) as resp:
                        if resp.status_code >= 400:
                            raw_err = resp.read().decode("utf-8", errors="replace")
                            low_err = raw_err.lower()
                            # Some endpoints reject reasoning_effort="none"; strip it and retry once seamlessly
                            if (
                                resp.status_code in (400, 422)
                                and "reasoning_effort" in payload
                                and ("reasoning" in low_err or "unknown" in low_err or "unrecognized" in low_err or "extra" in low_err)
                            ):
                                payload.pop("reasoning_effort", None)
                                continue
                            # Some endpoints reject stream:true with HTTP 400; retry once non-streaming
                            if resp.status_code == 400 and "stream" in low_err and payload.get("stream"):
                                payload["stream"] = False
                                use_stream = False
                                continue
                            last_warning = _format_http_error(resp.status_code, raw_err)
                            if (
                                resp.status_code in _TRANSIENT_HTTP_STATUSES
                                and attempt < max_attempts
                                and time.monotonic() + 2.0 < deadline
                            ):
                                wait_s = min(1.5 * attempt, max(0.5, deadline - time.monotonic() - 1.0))
                                logger.info(
                                    "Vision API returned transient HTTP %d on %s; retrying in %.1fs (%d/%d)",
                                    resp.status_code,
                                    image_path.name,
                                    wait_s,
                                    attempt,
                                    max_attempts,
                                )
                                if _sleep_cancellable(wait_s, cancel_event):
                                    return OCRResult(
                                        text="",
                                        confidence=None,
                                        engine=f"vision:{model}",
                                        available=True,
                                        warning="Stopped by user",
                                    )
                                continue
                            return OCRResult(
                                text="",
                                confidence=None,
                                engine=f"vision:{model}",
                                available=True,
                                warning=last_warning,
                            )

                        ctype = (resp.headers.get("content-type") or "").lower()
                        if "text/event-stream" in ctype or "ndjson" in ctype:
                            content, warning_msg = _read_sse_stream(
                                resp, model=model, cancel_event=cancel_event
                            )
                        else:
                            # Proxy ignored stream:true and returned standard JSON
                            raw_body = resp.read().decode("utf-8", errors="replace")
                            if raw_body.lstrip().startswith("data:"):
                                content, warning_msg = _read_sse_stream(
                                    httpx.Response(200, content=raw_body.encode("utf-8")),
                                    model=model,
                                    cancel_event=cancel_event,
                                )
                            else:
                                import json as _json

                                content, warning_msg = _parse_non_stream_response(
                                    _json.loads(raw_body), use_ollama=False, model=model
                                )
                        return OCRResult(
                            text=content,
                            confidence=None,
                            engine=f"vision:{model}",
                            available=True,
                            warning=warning_msg,
                        )
                else:
                    resp = client.post(endpoint, headers=headers, json=payload)
                    if resp.status_code >= 400:
                        if (
                            resp.status_code in (400, 422)
                            and "reasoning_effort" in payload
                            and any(t in resp.text.lower() for t in ("reasoning", "unknown", "unrecognized", "extra"))
                        ):
                            payload.pop("reasoning_effort", None)
                            continue
                        last_warning = _format_http_error(resp.status_code, resp.text)
                        if (
                            resp.status_code in _TRANSIENT_HTTP_STATUSES
                            and not use_ollama
                            and attempt < max_attempts
                        ):
                            wait_s = 1.5 * attempt
                            logger.info(
                                "Vision API returned transient HTTP %d on %s; retrying in %.1fs (%d/%d)",
                                resp.status_code,
                                image_path.name,
                                wait_s,
                                attempt,
                                max_attempts,
                            )
                            if _sleep_cancellable(wait_s, cancel_event):
                                return OCRResult(
                                    text="",
                                    confidence=None,
                                    engine=f"vision:{model}",
                                    available=True,
                                    warning="Stopped by user",
                                )
                            continue
                        return OCRResult(
                            text="",
                            confidence=None,
                            engine=f"vision:{model}",
                            available=True,
                            warning=last_warning,
                        )
                    content, warning_msg = _parse_non_stream_response(
                        resp.json(), use_ollama=use_ollama, model=model
                    )
                    return OCRResult(
                        text=content,
                        confidence=None,
                        engine=f"vision:{model}",
                        available=True,
                        warning=warning_msg,
                    )
            except (httpx.RemoteProtocolError, httpx.ReadError, httpx.ConnectError) as exc:
                detail = str(exc).strip() or type(exc).__name__
                last_warning = f"Vision AI connection dropped: {detail}"
                if not use_ollama and attempt < max_attempts:
                    wait_s = 1.5 * attempt
                    logger.info(
                        "Vision API connection error on %s (%s); retrying in %.1fs (%d/%d)",
                        image_path.name,
                        detail,
                        wait_s,
                        attempt,
                        max_attempts,
                    )
                    if _sleep_cancellable(wait_s, cancel_event):
                        return OCRResult(
                            text="",
                            confidence=None,
                            engine=f"vision:{model}",
                            available=True,
                            warning="Stopped by user",
                        )
                    continue
                break
            except httpx.TimeoutException:
                logger.warning("Vision AI timed out on %s (attempt %d/%d)", image_path.name, attempt, max_attempts)
                last_warning = f"Vision AI timed out after {timeout_seconds}s."
                if not use_ollama and attempt < max_attempts and time.monotonic() + 2.0 < deadline:
                    if _sleep_cancellable(1.5 * attempt, cancel_event):
                        return OCRResult(
                            text="",
                            confidence=None,
                            engine=f"vision:{model}",
                            available=True,
                            warning="Stopped by user",
                        )
                    continue
                break
            except Exception as exc:
                detail = str(exc).strip() or type(exc).__name__
                logger.warning("Vision AI failed on %s: %s", image_path.name, detail)
                return OCRResult(
                    text="",
                    confidence=None,
                    engine=f"vision:{model}",
                    available=True,
                    warning=f"Vision AI failed: {detail}",
                )

    return OCRResult(
        text="",
        confidence=None,
        engine=f"vision:{model}",
        available=True,
        warning=last_warning or "Vision AI failed to read this page.",
    )
