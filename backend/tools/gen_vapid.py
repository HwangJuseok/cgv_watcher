"""웹 푸시용 VAPID 키 만들기.

실행: backend/.venv/bin/python -m backend.tools.gen_vapid [저장 경로=secrets/vapid_private.pem]
- 개인키(PEM)는 지정한 경로에만 저장한다. secrets/ 와 vapid_private*.pem 은 .gitignore 대상이라 커밋되지 않는다.
- 이미 파일이 있으면 덮어쓰지 않는다(키를 바꾸면 기존 브라우저 구독이 모두 무효가 되므로).
- 출력된 줄을 .env에 직접 넣고 api·worker를 다시 시작한다. VAPID_SUBJECT는 연락용 mailto: 주소나 https URL로 직접 채운다.
"""
from __future__ import annotations

import base64
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def main():
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "secrets/vapid_private.pem")
    if path.exists():
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        print(f"이미 있는 키를 씁니다: {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
        path.chmod(0o600)
        print(f"새 키를 만들었습니다: {path}")
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    pub = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    print("\n.env에 넣을 줄:")
    print("WEBPUSH_ENABLED=true")
    print(f"VAPID_PRIVATE_KEY_PATH={path}")
    print(f"VAPID_PUBLIC_KEY={pub}")
    print("VAPID_SUBJECT=mailto:<연락 받을 주소>")


if __name__ == "__main__":
    main()
