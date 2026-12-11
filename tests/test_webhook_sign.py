"""固定测试向量与验签边界：全部断言基于真实 HMAC-SHA256 计算结果。"""

import hashlib
import json

import pytest

from webhook.sign_verify import (
    SignatureError,
    build_signature_header,
    compute_signature,
    is_valid_signature,
    parse_signature_header,
    verify_signature,
)

# 固定向量：密钥、时间戳、请求体三者都不随测试运行变化。
SIGNING_KEY = "whsec_demo_2f7a9c41e8b54d06a3c1"
TIMESTAMP = 1765000000
BODY_TEXT = '{"id":"evt_01J9Z6Q0K3M4N5P6Q7R8S9T0V","type":"booking.confirmed","version":"2026-01-01","occurred_at":"2026-12-11T02:13:20Z","org_id":"0b0f5f2e-3c1a-4a55-9a3e-6d1c2b3a4f50","data":{"booking_id":"bk_20261211_0007","space_id":"sp_room_a","start_at":"2026-12-12T01:00:00Z","end_at":"2026-12-12T03:00:00Z"}}'
BODY = BODY_TEXT.encode("utf-8")
BODY_SHA256 = "39abe1d00d9edd62a179c860a47862a1af8c3b77ea6c3d58b65a6807f9bf461e"
EXPECTED_SIGNATURE = "534d071460a77845d916cbc464970053aea20c13a51f7bf1762539d60629f460"
EXPECTED_HEADER = "t=1765000000,v1=534d071460a77845d916cbc464970053aea20c13a51f7bf1762539d60629f460"


def test_fixed_vector_body_is_canonical() -> None:
    """向量本身可复现：JSON 紧凑序列化后的字节哈希固定。"""
    assert hashlib.sha256(BODY).hexdigest() == BODY_SHA256
    assert json.loads(BODY)["type"] == "booking.confirmed"


def test_fixed_vector_signature_matches() -> None:
    """签名与公开测试向量逐字符相同。"""
    assert compute_signature(SIGNING_KEY, TIMESTAMP, BODY) == EXPECTED_SIGNATURE


def test_build_signature_header_matches_vector() -> None:
    """发送端构造的签名头与向量一致。"""
    assert build_signature_header(SIGNING_KEY, TIMESTAMP, BODY) == EXPECTED_HEADER


def test_parse_signature_header_returns_parts() -> None:
    parts = parse_signature_header(EXPECTED_HEADER)
    assert parts.timestamp == TIMESTAMP
    assert parts.signature == EXPECTED_SIGNATURE


def test_verify_accepts_fixed_vector() -> None:
    """用向量验签通过（时间取向量时刻 +10 秒）。"""
    verify_signature(SIGNING_KEY, EXPECTED_HEADER, BODY, now=TIMESTAMP + 10)
    assert is_valid_signature(SIGNING_KEY, EXPECTED_HEADER, BODY, now=TIMESTAMP + 10)


def test_verify_rejects_tampered_body() -> None:
    tampered = BODY.replace(b"bk_20261211_0007", b"bk_20261211_0008")
    assert tampered != BODY
    with pytest.raises(SignatureError) as caught:
        verify_signature(SIGNING_KEY, EXPECTED_HEADER, tampered, now=TIMESTAMP + 10)
    assert caught.value.code == "signature_mismatch"


def test_verify_rejects_wrong_secret() -> None:
    with pytest.raises(SignatureError) as caught:
        verify_signature("whsec_other", EXPECTED_HEADER, BODY, now=TIMESTAMP + 10)
    assert caught.value.code == "signature_mismatch"


@pytest.mark.parametrize("offset", [301, -301])
def test_verify_rejects_timestamp_outside_tolerance(offset: int) -> None:
    """容忍窗口默认 300 秒，两侧越界都拒绝。"""
    with pytest.raises(SignatureError) as caught:
        verify_signature(SIGNING_KEY, EXPECTED_HEADER, BODY, now=TIMESTAMP + offset)
    assert caught.value.code == "timestamp_out_of_tolerance"


def test_verify_accepts_timestamp_at_tolerance_edge() -> None:
    verify_signature(SIGNING_KEY, EXPECTED_HEADER, BODY, now=TIMESTAMP + 300)


@pytest.mark.parametrize(
    "header",
    [
        "",
        "t=1765000000",
        "v1=" + EXPECTED_SIGNATURE,
        "t=1765000000,v1=" + EXPECTED_SIGNATURE.upper(),
        "t=1765000000,v2=" + EXPECTED_SIGNATURE,
        "t=1765000000,v1=" + EXPECTED_SIGNATURE + ",v1=" + EXPECTED_SIGNATURE,
        "t=abc,v1=" + EXPECTED_SIGNATURE,
        "t=1765000000, v1=" + EXPECTED_SIGNATURE,
    ],
)
def test_verify_rejects_malformed_header(header: str) -> None:
    with pytest.raises(SignatureError) as caught:
        verify_signature(SIGNING_KEY, header, BODY, now=TIMESTAMP + 10)
    assert caught.value.code in {"missing_signature", "malformed_signature"}


def test_verify_accepts_previous_secret_during_rotation() -> None:
    """轮换窗口内：上一把密钥仍可通过验签。"""
    verify_signature(
        "whsec_new",
        EXPECTED_HEADER,
        BODY,
        now=TIMESTAMP + 10,
        previous_secret=SIGNING_KEY,
    )


def test_verify_rejects_when_both_secrets_fail() -> None:
    with pytest.raises(SignatureError):
        verify_signature(
            "whsec_new",
            EXPECTED_HEADER,
            BODY,
            now=TIMESTAMP + 10,
            previous_secret="whsec_old_other",
        )


def test_empty_secret_rejected() -> None:
    with pytest.raises(ValueError):
        compute_signature("", TIMESTAMP, BODY)


def test_body_must_be_bytes() -> None:
    with pytest.raises(TypeError):
        compute_signature(SIGNING_KEY, TIMESTAMP, BODY_TEXT)  # type: ignore[arg-type]


def test_unicode_body_round_trip() -> None:
    """请求体含中文时按 UTF-8 原始字节签名，不重新序列化。"""
    body = json.dumps({"id": "evt_中文", "type": "event.published"}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header = build_signature_header(SIGNING_KEY, TIMESTAMP, body)
    verify_signature(SIGNING_KEY, header, body, now=TIMESTAMP)
