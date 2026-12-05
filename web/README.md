# 웹 앱 (PWA)

CGV 특별관 예매 오픈 알림의 웹 화면입니다. Vite + React + TypeScript로 만들었습니다. 디자인 방향은 [design/DESIGN.md](../design/DESIGN.md)를 따릅니다.

## 화면

- 코드 로그인: 텔레그램 봇에서 `/link`로 받은 6자리 코드를 입력합니다.
- 규칙 목록: 규칙마다 7일 단위 주간 예보 띠와 열린 날의 회차를 보여 줍니다.
- 지금 열린 회차: 열린 회차를 열림 띠로 모아 보여 줍니다.
- 규칙 만들기·고치기: 영화 → 극장 → 상영관 → 날짜 → 시간·알림 → 확인 순서로 진행합니다.
- 알림 내역: 받은 알림과 채널별 발송 상태를 보여 줍니다.
- 설정: 채널 켜고 끄기, 새 특별관 영화 알림, 테스트 알림, 웹 푸시, 로그아웃을 다룹니다.

## 실행

```bash
cd web
npm install
npm run build       # 토큰 생성 → 타입 검사 → web/dist 빌드
```

빌드한 결과(`web/dist`)는 백엔드 api가 직접 서빙합니다. 폴더가 있으면 자동으로 켜지고(다른 위치는 `WEB_DIST_DIR`로 지정), `/api/v1` 밖의 경로는 모두 index.html로 갑니다(SPA fallback).

개발 중에는 `npm run dev`를 씁니다. 이 경우 `/api` 요청은 `API_ORIGIN`(기본값 `http://127.0.0.1:8000`)으로 넘깁니다.

## 디자인 토큰

`design/tokens.json`이 원본입니다. `npm run tokens`(build·dev에 포함)를 실행하면 `src/styles/tokens.css`를 다시 만듭니다. 색과 크기는 tokens.json에서만 고칩니다.

## 스크린샷

```bash
backend/.venv/bin/python web/scripts/shots.py --origin http://127.0.0.1:8765 --token-file <토큰 파일> --out design/screenshots
```

- Chrome 헤드리스로 로그인 상태, 다크 모드, 아이폰, 200% 글자를 재현해 찍습니다.
- 토큰은 파일로만 넘깁니다. 화면이나 로그에 출력하지 않습니다.

## 웹 푸시

- 서버에서 VAPID 키를 설정해야 켜집니다. 키는 `backend/tools/gen_vapid.py`로 만듭니다.
- 아이폰은 홈 화면에 추가한 앱에서만 웹 푸시를 받을 수 있습니다(iOS 16.4 이상).
- 서비스 워커(`public/sw.js`)는 알림 표시와 알림 눌렀을 때 열기만 맡습니다. 캐시는 하지 않습니다.
