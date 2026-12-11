"""Webhook HMAC-SHA256 签名与验签参考实现，只依赖 Python 标准库。

签名串为 ``{timestamp}.{raw_body}``：timestamp 为 Unix 秒，raw_body 为
HTTP 请求体的原始字节（不是重新序列化后的 JSON）。签名算法为
HMAC-SHA256，输出 64 位小写十六进制。

请求头格式::

    X-Webhook-Signature: t=1765000000,v1=3f...（64 位十六进制）

验签顺序：

1. 解析 t 与 v1，缺失、字段多余或格式非法一律拒绝；
2. 校验 ``|now - t| <= tolerance_seconds``（默认 300 秒），超出即视为重放；
3. 用 ``hmac.compare_digest`` 做定长比较，禁止用 ``==`` 比较字符串；
4. 密钥轮换期（默认 24 小时）内主密钥失败时，再用上一把密钥验一次。

设计约束：签名密钥与 OAuth client_secret 分离；密钥只在服务端保存哈希，
签发明文仅展示一次。
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass

SIGNATURE_VERSION = "v1"
DEFAULT_TOLERANCE_SECONDS = 300

# 只接受规范的 ``t=<秒>,v1=<64 位小写十六进制>``，避免解析歧义。
_HEADER_RE = re.compile(r"^t=(\d{1,12}),v1=([0-9a-f]{64})$")


class SignatureError(ValueError):
    """验签失败；``code`` 为稳定的机器可读原因，便于审计与告警。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SignatureParts:
    """解析后的签名头。"""

    timestamp: int
    signature: str


def compute_signature(secret: str, timestamp: int, body: bytes) -> str:
    """计算签名：HMAC-SHA256(secret, f"{timestamp}." + raw_body) 的小写十六进制。"""
    if not isinstance(body, (bytes, bytearray)):
        raise TypeError("body 必须是 bytes：先用原始请求体字节验签，不要先做 JSON 反序列化")
    if not isinstance(secret, str) or not secret:
        raise ValueError("secret 不能为空")
    message = str(int(timestamp)).encode("ascii") + b"." + bytes(body)
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def build_signature_header(secret: str, timestamp: int, body: bytes) -> str:
    """构造发送端使用的签名头（示例与自测用，生产发送逻辑同此算法）。"""
    signature = compute_signature(secret, timestamp, body)
    return f"t={int(timestamp)},{SIGNATURE_VERSION}={signature}"


def parse_signature_header(header: str) -> SignatureParts:
    """严格解析签名头；任何不规范形态都抛 ``SignatureError``。"""
    if not isinstance(header, str) or not header:
        raise SignatureError("missing_signature", "缺少 X-Webhook-Signature 头")
    match = _HEADER_RE.match(header.strip())
    if match is None:
        raise SignatureError("malformed_signature", "签名头格式非法")
    return SignatureParts(timestamp=int(match.group(1)), signature=match.group(2))


def verify_signature(
    secret: str,
    header: str,
    body: bytes,
    *,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now: int | None = None,
    previous_secret: str | None = None,
) -> None:
    """验签通过返回 ``None``，失败抛 ``SignatureError``。

    ``previous_secret`` 只在密钥轮换窗口内使用：主密钥验签失败时再尝试一次，
    两把都失败才判失败。
    """
    parts = parse_signature_header(header)
    current = int(time.time()) if now is None else int(now)
    if abs(current - parts.timestamp) > int(tolerance_seconds):
        raise SignatureError("timestamp_out_of_tolerance", "时间戳超出容忍窗口")
    if not hmac.compare_digest(
        compute_signature(secret, parts.timestamp, body), parts.signature
    ):
        if previous_secret:
            if hmac.compare_digest(
                compute_signature(previous_secret, parts.timestamp, body),
                parts.signature,
            ):
                return
        raise SignatureError("signature_mismatch", "签名不匹配")


def is_valid_signature(
    secret: str,
    header: str,
    body: bytes,
    *,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now: int | None = None,
    previous_secret: str | None = None,
) -> bool:
    """布尔包装：内部仍走 ``verify_signature``，便于调用方分支处理。"""
    try:
        verify_signature(
            secret,
            header,
            body,
            tolerance_seconds=tolerance_seconds,
            now=now,
            previous_secret=previous_secret,
        )
    except SignatureError:
        return False
    return True
