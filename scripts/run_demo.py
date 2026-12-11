"""一条命令演示签名、验签通过、篡改后验签失败；退出码 0 表示演示符合预期。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from webhook.sign_verify import (  # noqa: E402
    SignatureError,
    build_signature_header,
    verify_signature,
)

SIGNING_KEY = "whsec_demo_2f7a9c41e8b54d06a3c1"
TIMESTAMP = 1765000000
BODY = b'{"event_id":"evt_01","type":"booking.confirmed","org_id":"org_demo"}'


def main() -> int:
    header = build_signature_header(SIGNING_KEY, TIMESTAMP, BODY)
    print("signature header:", header)
    verify_signature(SIGNING_KEY, header, BODY, now=TIMESTAMP + 5)
    print("verify(original) -> True")

    tampered = BODY.replace(b"confirmed", b"cancelled")
    try:
        verify_signature(SIGNING_KEY, header, tampered, now=TIMESTAMP + 5)
    except SignatureError as exc:
        print("verify(tampered) -> False:", exc)
        return 0

    print("verify(tampered) -> UNEXPECTED PASS")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
