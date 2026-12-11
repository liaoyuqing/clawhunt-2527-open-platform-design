"""Webhook 签名、验签与投递策略的参考实现（仅标准库）。"""

from .delivery_policy import (
    BACKOFF_SECONDS,
    MAX_ATTEMPTS,
    EventDeduplicator,
    attempt_schedule,
    retry_delays,
    should_retry,
)
from .sign_verify import (
    DEFAULT_TOLERANCE_SECONDS,
    SIGNATURE_VERSION,
    SignatureError,
    SignatureParts,
    build_signature_header,
    compute_signature,
    is_valid_signature,
    parse_signature_header,
    verify_signature,
)

__all__ = [
    "BACKOFF_SECONDS",
    "DEFAULT_TOLERANCE_SECONDS",
    "EventDeduplicator",
    "MAX_ATTEMPTS",
    "SIGNATURE_VERSION",
    "SignatureError",
    "SignatureParts",
    "attempt_schedule",
    "build_signature_header",
    "compute_signature",
    "is_valid_signature",
    "parse_signature_header",
    "retry_delays",
    "should_retry",
    "verify_signature",
]
