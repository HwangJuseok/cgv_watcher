# CGV Watcher 백엔드 (1단계)

하나의 DB(SQLite, WAL)를 공유하는 세 프로세스로 동작합니다. 셋은 따로 재시작할 수 있고 하나가 죽어도 나머지는 계속 돕니다.

| 프로세스 | 실행 | 하는 일 |
|---|---|---|
| api | `python -m backend.api` | REST API `/api/v1`, 웹 정적 파일(`web/dist`가 있을 때) |
| worker | `python -m backend.worker` | 감시 스케줄러, 알림 발송, 규칙 만료·카탈로그 정리 |
| bot | `python -m backend.bot` | 텔레그램 봇(규칙 등록·조회·삭제, `/link`) |

알림 발송은 worker가 텔레그램 Bot API를 직접 호출합니다. **bot 프로세스가 꺼져 있어도 알림은 나갑니다.**

## 설치

```bash
# Python 3.12 (이 맥에는 ~/.local/bin/python3.12 가 있음)
python3.12 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements-dev.txt
cp .env.example .env   # 값 채우기. TELEGRAM_BOT_TOKEN, ADMIN_TELEGRAM_IDS 는 꼭
```

Intel 맥에서는 최신 `cryptography`의 바이너리 휠이 없어 48.0.1로 고정했습니다.

## 실행

저장소 루트에서 터미널 3개로:

```bash
backend/.venv/bin/python -m backend.worker
backend/.venv/bin/python -m backend.api      # http://127.0.0.1:8000/docs
backend/.venv/bin/python -m backend.bot
```

테스트: `backend/.venv/bin/python -m pytest`

## 처음 쓰는 순서

1. 봇에서 `/start` → 답장에 텔레그램 ID가 보입니다. `.env`의 `ADMIN_TELEGRAM_IDS`에 넣고 worker·api·bot을 다시 시작합니다.
2. 영화·극장을 카탈로그에 추가합니다(아래 "카탈로그" 참고). 2·3단계 웹·앱이 생기기 전에는 API로 추가합니다.
3. 봇에서 `/new`로 규칙을 만듭니다. `/list`로 상태를 봅니다.

### API 토큰 받기 (curl)

```bash
# 봇에서 /link → 6자리 코드
curl -s -X POST localhost:8000/api/v1/auth/exchange -H 'content-type: application/json' \
  -d '{"code":"123456","device_name":"mac"}'
# 응답의 token을 TOKEN 변수에
export TOKEN=...
```

### 카탈로그 (영화·극장 추가)

CGV 접근 원칙상 기존에 쓰던 요청(`searchSchByMov`) 하나만 씁니다. 이 요청은 영화 코드·극장 코드·날짜를 알아야 보낼 수 있어서, **영화 목록·극장 목록을 자동으로 가져올 수 없습니다.** 그래서:

- 영화·극장은 직접 추가합니다. 이름은 대충 넣어도 됩니다. 감시 중 실제 응답이 오면 응답의 영화명·극장명으로 자동 보정되고(`name_verified`), 관리자에게 알림이 갑니다.
- 응답에서 확인되는 상영관(번호·이름·종류)은 자동으로 `theater_screens`에 쌓입니다.
- 회차를 본 적 있는 영화가 7일 넘게 어떤 날짜에서도 회차가 없으면 비활성 처리됩니다(이력은 남음).

```bash
curl -s -X POST localhost:8000/api/v1/catalog/movies -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"movie_no":"30001323","name":"오디세이"}'
curl -s -X POST localhost:8000/api/v1/catalog/theaters -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"code":"0013","name":"용산","region":"서울"}'
```

**극장 코드 주의:** `0013`으로 요청하면 응답은 `P013 씨네드쉐프 용산`입니다. 새 백엔드는 응답 극장을 기준으로 이름을 고치고 `code_mismatch=true`로 표시합니다. 용산아이파크몰의 올바른 요청 코드는 확인하지 못했습니다.

## 환경변수

`.env.example`에 전부 있습니다. 중요한 것만:

| 이름 | 기본값 | 설명 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | 봇 토큰 (커밋 금지) |
| `ADMIN_TELEGRAM_IDS` | — | 관리자 텔레그램 ID, 쉼표 구분. 차단·오류 경고를 받고 `/api/v1/admin/*`을 쓸 수 있음 |
| `DB_PATH` | `data/cgv_watcher.db` | 세 프로세스가 같은 값을 써야 함 |
| `CGV_REQUEST_MIN_INTERVAL_SEC` | 3 | 전체 요청 사이 최소 간격. 1.5 미만은 설정 거부 |
| `CGV_MAX_REQUESTS_PER_HOUR` | 240 | 전체 요청 수 상한(최근 1시간). 재시작해도 DB 기록으로 이어서 계산 |
| `CGV_INTERVAL_{HOT,WARM,COLD,FAR}_SEC` | 60/180/600/1800 | 우선순위별 조회 주기 |
| `WATCH_HORIZON_DAYS` | 21 | "오늘 이후 전부"·주말·요일 조건이 내다보는 일수 |
| `CGV_BLOCK_BACKOFF_BASE_SEC` | 1800 | 차단 감지 시 첫 대기. 다시 차단되면 2배씩, 최대 6시간 |
| `NOTIFY_BATCH_WINDOW_SEC` | 5 | 이 시간 안에 쌓인 알림을 한 메시지로 |
| `BOOKING_URL_TEMPLATE` | `https://cgv.co.kr/` | 알림의 예매 링크. `{movie_no}` `{theater_code}` `{date}` 사용 가능 |
| `APNS_*`, `WEBPUSH_*`, `VAPID_*` | 꺼짐 | 3단계·2단계에서 설정 |

## 감지 방식

- **조회 대상**: 활성 규칙을 모두 합친 (영화, 극장, 날짜) 집합. 같은 대상은 한 번만 조회. 지난 날짜, 그리고 "첫 오픈만" 규칙이 원하는 상영관이 이미 모두 열린 대상은 뺍니다.
- **우선순위**: 그 영화·극장에서 회차가 확인된 가장 먼 날짜의 다음 1~2일은 hot(60초), 회차가 있는 날짜는 warm(180초), 먼 날짜일수록 cold·far. 변화 없는 조회가 이어지면 최대 2배까지 늘립니다. 전체 속도 상한은 별도로 강제합니다.
- **판정**: 회차 필드(`sascnsGradCd/Nm`, `movkndDsplNm`, `frSeatCnt`, `salEndTm` 등)로만 판단합니다. 잔여석이 있고 판매 마감 전이면 "열림".
- **이벤트**: 상영관 종류별로 "열린 회차 없음 → 있음"이면 `opened`, 이미 열린 종류에 처음 보는 회차가 열리면 `new_showtime`. 이벤트는 고유 키로 DB에 남아 재시작해도 다시 보내지 않습니다.
- **알림 방식**: 규칙마다 "조합별 첫 오픈만"(once) 또는 "새 회차마다"(every). 규칙을 새로 만들면 이미 열려 있는 회차를 바로 알려 줍니다.
- **차단**: 403·429·503·Cloudflare 챌린지는 "차단"으로 보고 모든 조회를 멈춥니다(30분 → 1시간 → … 최대 6시간). 연속 오류 5회도 차단 의심으로 같은 처리. 관리자에게 텔레그램 경고만 보내고 우회는 하지 않습니다.

### 상영관 종류 분류

관리자가 확정한 (`sascnsGradCd`, `movkndDsplNm`) 매핑 → `movkndDsplNm` 값 → `sascnsGradNm` 값 순으로 봅니다.

실제 응답으로 확인한 값(2026-12-05):

| 극장 | sascnsGradCd | sascnsGradNm | movkndDsplNm | 상영관명 | 분류 |
|---|---|---|---|---|---|
| 씨네드쉐프 용산(P013) | 05 | TEMPUR CINEMA | 2D | 템퍼 시네마 A/B | TEMPUR |
| CGV 영등포타임스퀘어(0059) | 08 | 프리미엄관 | SCREENX 2D | 6관[SCREENX] (리클라이너,Laser) | SCREENX |

등급 08 "프리미엄관"은 여러 특별관을 묶는 포괄 등급으로 보여서, 등급 코드만으로는 종류를 정하지 않습니다. IMAX·4DX 회차의 실제 값은 아직 확인하지 못했습니다. 처음 보는 (등급, 포맷) 조합이 나오면 관리자에게 자동 분류 결과를 알리고 확정을 요청합니다.

```bash
curl -s localhost:8000/api/v1/admin/screen-grades -H "authorization: Bearer $TOKEN"
curl -s -X PUT localhost:8000/api/v1/admin/screen-grades -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"grade_cd":"08","movknd":"SCREENX 2D","screen_type":"SCREENX"}'
```

## API 요약 (`/api/v1`, 전부 `Authorization: Bearer <토큰>` 필요)

| 분류 | 경로 |
|---|---|
| 인증 | `POST /auth/exchange`(코드→토큰, 토큰 불필요), `GET /auth/me`, `POST /auth/logout`, `PATCH /me`(새 영화 알림 on/off) |
| 카탈로그 | `GET/POST /catalog/movies`, `GET/POST /catalog/theaters`, `PATCH /catalog/theaters/{code}`(관리자), `GET /catalog/regions`, `GET /catalog/theaters/{code}/screens`, `GET /catalog/screen-types` |
| 규칙 | `GET/POST /rules`, `GET/PATCH/DELETE /rules/{id}` (`PATCH {"status":"paused"}`로 일시 중지) |
| 채널 | `GET/POST /channels`, `PATCH /channels/{id}`(on/off), `DELETE /channels/{id}`, `GET /channels/webpush/vapid-public-key` |
| 알림 | `GET /notifications`(이력, 채널별 발송 상태), `POST /notifications/test` |
| 관리자 | `GET /admin/stats`(요청 수·오류율·차단·감지 지연), `GET /admin/screen-grades`, `PUT /admin/screen-grades` |

자세한 스키마는 api 실행 후 `/docs`.

## 기존 서버에서 갈아타기 (알림 공백 없이)

전제: 같은 봇 토큰으로 **폴링하는 프로세스는 하나만** 있어야 합니다(둘이면 409 Conflict). 새 worker는 폴링하지 않고 `sendMessage`만 쓰므로 기존 서버와 동시에 떠 있어도 충돌하지 않습니다.

참고: 기존 `crawler.py`는 감시 대상이 하나라도 있으면 `KeyError`로 크롤러 태스크가 죽어(0단계 확인) 실제로는 알림이 나가지 않는 상태입니다.

1. 기존 서버가 도는 곳에서 DB를 복사해 둡니다: `cp data/user_data.db data/user_data.backup.db`
2. 새 백엔드 설치, `.env`에 `ADMIN_TELEGRAM_IDS` 추가.
3. 이관 미리보기 → 반영:
   ```bash
   backend/.venv/bin/python -m backend.scripts.migrate_legacy --legacy data/user_data.db
   backend/.venv/bin/python -m backend.scripts.migrate_legacy --legacy data/user_data.db --apply
   ```
   지난 날짜, 텔레그램 ID 없는 iOS 등록은 건너뜁니다. 예전 "2D" 조건은 "일반"으로 옮기고 경고를 표시합니다(예전 판정이 거의 항상 참이었으므로 정말 필요한지 확인).
4. **worker와 api를 먼저 띄웁니다** (기존 서버는 그대로). 이때부터 새 시스템이 감시·알림을 합니다. 로그에 `조회 … → ok`가 나오는지, `/api/v1/admin/stats`에 차단이 없는지 확인합니다.
5. 기존 서버(`python main.py`)를 끄고 **바로** `python -m backend.bot`을 띄웁니다. 봇 명령이 몇 초 응답하지 않을 뿐, 알림은 worker가 계속 보냅니다.
6. 텔레그램에서 `/start`, `/list`로 이관된 규칙을 확인합니다. 예전 봇의 하단 버튼을 누르면 새 위저드로 안내됩니다.
7. 되돌리기: 새 bot을 끄고 기존 `main.py`를 다시 띄우면 됩니다(기존 DB는 읽기만 했으므로 그대로).

## 알려진 한계 (확인하지 못한 것)

- 예매 딥링크: 기존 링크 `m.cgv.co.kr/Schedule/?tc=…&d=…`는 cgv.co.kr 메인으로 리다이렉트됩니다(2026-12-05 확인). 극장·날짜까지 바로 여는 새 링크 형식은 확인하지 못해 기본값을 메인 페이지로 두었습니다.
- IMAX·4DX의 실제 `sascnsGradCd/Nm`·`movkndDsplNm` 값 (ScreenX는 확인됨).
- 새 영화 자동 발견: 영화 목록 요청을 쓰지 않으므로 "새로 등록되는 특별관 영화 전부" 규칙은 카탈로그에 새로 추가된 영화를 대상으로 합니다. 새 영화 알림도 카탈로그에 있는 영화의 특별관 회차가 처음 확인될 때 나갑니다.
- APNs·웹 푸시는 코드와 단위 테스트만 있고 실제 발송은 3단계·2단계에서 확인합니다.
