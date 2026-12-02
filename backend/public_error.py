"""Public error values: stable code, clean message, retryable flag.

A provider failure resolves to a stable code and an app-authored clean message.
The provider's raw explanation stays server-side, where the owning layer logs
it, so no upstream body, request id, or credential reaches the browser frame.
Frame callers may pass an explicit message to show verbatim, such as a
refusal's own wording.
"""

_SAFE_MESSAGES = {
    "auth": "sign-in required or the provider key was rejected",
    "rate_limited": "the provider rate limit was reached",
    "provider_balance": "the provider account has insufficient balance",
    "provider_unavailable": "the provider is unavailable",
    "provider_rejected": "the provider rejected the request",
    "network": "the connection to the provider failed",
    "internal": "the reply failed",
    "provider_error": "the provider reported a failure",
    "refusal": "the model declined to answer",
    "stream_interrupted": "the response was interrupted before it finished",
    "unknown": "the reply failed",
}


def classify(error) -> tuple[str, bool]:
    status = getattr(error, "status", None) or getattr(error, "status_code", None)
    if status in (401, 403):
        return "auth", False
    if status == 429:
        return "rate_limited", True
    if status == 402:
        return "provider_balance", False
    if status in (400, 404, 413, 422):
        return "provider_rejected", False
    if isinstance(status, int) and 500 <= status < 600:
        return "provider_unavailable", True
    if isinstance(error, (TimeoutError, ConnectionError)):
        return "network", True
    # Anthropic SSE errors raise through APIStatusError with status 200 and the error body in error.body.
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        error_type = body.get("error", {}).get("type")
        if error_type in ("overloaded_error", "api_error"):
            return "provider_unavailable", True
    return "internal", False


def public_error(error, code: str | None = None, retryable: bool | None = None) -> dict:
    if isinstance(error, dict):
        resolved = error.get("code") or code or "unknown"
        message = str(error.get("message") or _SAFE_MESSAGES.get(resolved, _SAFE_MESSAGES["unknown"]))
        retry = error.get("retryable")
        if retry is None:
            retry = retryable
        return {"code": resolved, "message": message, "retryable": bool(retry)}
    if isinstance(error, BaseException):
        resolved, retry = classify(error)
        resolved = code or resolved
        if retryable is not None:
            retry = retryable
        return {
            "code": resolved,
            "message": _SAFE_MESSAGES.get(resolved, _SAFE_MESSAGES["unknown"]),
            "retryable": retry,
        }
    # A bare string is an untrusted provider reason, not a safe message; never echo it.
    resolved = code or "provider_error"
    return {
        "code": resolved,
        "message": _SAFE_MESSAGES.get(resolved, _SAFE_MESSAGES["unknown"]),
        "retryable": bool(retryable),
    }


def error_frame(error, code: str | None = None, retryable: bool | None = None) -> dict:
    value = public_error(error, code, retryable)
    return {"error": value["message"], "code": value["code"], "retryable": value["retryable"]}
