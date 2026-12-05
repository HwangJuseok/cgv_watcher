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

## 상시 운영 (launchd 자동 시작·자동 재시작)

맥의 launchd 사용자 에이전트로 4개를 띄웁니다(sudo 불필요, 로그인 상태에서 동작).

| 에이전트 | 하는 일 |
|---|---|
| `com.cgvwatcher.worker` / `.api` / `.bot` | 각 프로세스. 로그인 시 자동 시작, 종료되면 30초 뒤 자동 재시작 |
| `com.cgvwatcher.caffeinate` | `caffeinate -s`: 전원 어댑터 연결 중 시스템 잠자기 방지(화면은 꺼져도 됨) |

```bash
deploy/launchd/manage.sh install          # 설치하고 바로 시작 (.env·가상환경 검사 포함). 다시 실행하면 재설치
deploy/launchd/manage.sh status           # 상태·PID·마지막 종료 코드·잠자기 방지 여부
deploy/launchd/manage.sh restart          # 전부 다시 시작 (.env를 바꾼 뒤). 하나만: restart worker
deploy/launchd/manage.sh logs worker      # 로그 마지막 50줄. 계속 보기: logs worker -f
deploy/launchd/manage.sh uninstall        # 전부 중지하고 제거
```

- 로그: `data/logs/<이름>.log` (5MB × 5개 회전). `<이름>.stderr.log`에는 로그 설정 전 크래시 출력만 남습니다.
- 설치된 파일: `~/Library/LaunchAgents/com.cgvwatcher.*.plist` (템플릿: `deploy/launchd/service.plist.template`)
- 이 저장소 폴더의 코드를 그대로 실행합니다. 코드를 바꾸거나 브랜치를 바꾼 뒤에는 `restart` 해야 반영됩니다.
- 재부팅 후에는 **로그인해야** 시작됩니다(사용자 에이전트). FileVault를 쓰면 자동 로그인이 안 되므로 재부팅 뒤 한 번 로그인하세요.

### 맥 잠자기 방지 (전원 연결·뚜껑 열린 상태 기준)

1. **caffeinate 에이전트** (위 `install`에 포함): 전원 어댑터에 연결된 동안 시스템 잠자기를 막습니다. 화면은 평소처럼 꺼집니다.
   확인: `pmset -g assertions | grep -i caffeinate` → `PreventSystemSleep` 항목이 보이면 동작 중.
2. **시스템 설정**(권장, 이중 안전장치): 시스템 설정 → 배터리 → 옵션… → "전원 어댑터 사용 시 디스플레이가 꺼져 있을 때 자동으로 잠자기 방지" 켜기.
   같은 효과를 터미널로: `sudo pmset -c sleep 0` (전원 연결 시 시스템 잠자기 끔), 확인 `pmset -g custom`.
3. 주의
   - **뚜껑을 닫으면 잠듭니다**(외부 모니터 없이 닫으면 위 설정과 관계없이). 운영 중에는 열어 두세요.
   - **배터리로 바뀌면** caffeinate -s 효과가 없어져 잠들 수 있습니다. 깨어나면 worker는 이어서 돌지만 그 사이 감시·알림이 멈춥니다.
   - 전원 연결 중 저전력 모드는 끄세요(타이머가 늦어질 수 있음).
   - macOS 업데이트 자동 재시작 뒤에는 로그인 전까지 멈춥니다.

### 운영 반영과 되돌리기

운영(launchd)은 이 저장소 폴더(`~/Projects/cgv_watcher`)의 코드를 그대로 실행합니다. 새 버전을 올릴 때:

```bash
cd ~/Projects/cgv_watcher
# 1) 운영 DB 백업 (실행 중에도 안전한 sqlite 백업)
mkdir -p data/backups
sqlite3 data/cgv_watcher.db ".backup data/backups/cgv_watcher-before-$(date +%Y%m%d-%H%M%S).db"
# 2) 지금 돌고 있는 커밋을 적어 둔다 (되돌릴 때 씀)
git rev-parse --short HEAD
# 3) 새 코드로 바꾸고 웹 빌드
git fetch origin && git checkout --detach <브랜치나 커밋>   # 예: origin/stage2-web
backend/.venv/bin/pip install -r backend/requirements.txt   # 의존성이 바뀐 경우만
(cd web && npm ci && npm run build)
backend/.venv/bin/python -m pytest -q tests
# 4) 다시 시작하고 확인
deploy/launchd/manage.sh restart && deploy/launchd/manage.sh status
curl -s http://127.0.0.1:8000/healthz          # {"ok":true}
deploy/launchd/manage.sh logs worker           # "감시 시작", 요청 계획 갱신 줄 확인
```

**되돌리기** (새 버전에서 문제가 생겼을 때):

```bash
cd ~/Projects/cgv_watcher
git checkout --detach <2)에서 적어 둔 커밋>
(cd web && npm run build)                       # 그 커밋에 web/이 없으면 생략(api가 웹 없이 뜸)
deploy/launchd/manage.sh restart
```

- DB 구조가 바뀌지 않았으면(`sqlite3 data/cgv_watcher.db "pragma user_version"` 값이 같으면) 코드만 되돌리면 됩니다. 이후 쌓인 기록도 그대로 남습니다.
- DB 구조가 바뀐 버전(마이그레이션)을 되돌릴 때만 DB도 백업으로 되돌립니다. 이 경우 백업 이후 기록(규칙·알림 내역 등)은 사라집니다.
  ```bash
  deploy/launchd/manage.sh uninstall                         # 세 프로세스를 모두 멈춘다
  cp data/backups/<백업 파일>.db data/cgv_watcher.db && rm -f data/cgv_watcher.db-wal data/cgv_watcher.db-shm
  git checkout --detach <이전 커밋>
  deploy/launchd/manage.sh install
  ```

반영 기록:

| 날짜 | 이전 → 새 커밋 | 백업 | DB 구조 |
|---|---|---|---|
| 2026-12-05 13:12 | de4951d(stage1-backend) → 3f8a5e2(stage2-web) | data/backups/cgv_watcher-before-stage2-20261205-131136.db | 변경 없음(user_version 5) |

## 처음 쓰는 순서

1. 봇에서 `/start` → 답장에 텔레그램 ID가 보입니다. `.env`의 `ADMIN_TELEGRAM_IDS`에 넣고 worker·api·bot을 다시 시작합니다.
2. worker가 처음 뜨면 카탈로그(CGV 지역·극장·영화 목록)를 바로 한 번 받아 옵니다(약 15초, 목록 요청 6건).
3. 봇에서 `/new` → 영화(이름 검색 가능) → 지역 → 극장(이름 검색 가능) → 상영관 → 날짜 → 시간대 → 알림 방식. `/list`로 상태를 봅니다.

### API 토큰 받기 (curl)

```bash
# 봇에서 /link → 6자리 코드
curl -s -X POST localhost:8000/api/v1/auth/exchange -H 'content-type: application/json' \
  -d '{"code":"123456","device_name":"mac"}'
# 응답의 token을 TOKEN 변수에
export TOKEN=...
```

### 카탈로그 (CGV 목록 자동 동기화)

극장·영화는 **CGV 목록에서 가져온 것만** 고를 수 있습니다. 코드를 직접 넣는 경로(API·봇)는 없습니다.

| 목록 요청 (GET, `https://cgv.co.kr/api/v1/booking/…`) | 용도 | 동기화 1회당 |
|---|---|---|
| `searchRegnList?coCd=A420` | 지역 9개 + 극장 171개 | 1건 |
| `searchAtktTopPostrList?coCd=A420&movNm=&div=&attrCd=` | 전체 영화 목록(예매율 포함) | 1건 |
| 같은 요청, `div=CUST_EXPO_MOVTYP_CD&attrCd=04/08/03/06` | IMAX / SCREENX / 4DX / DOLBY 상영 영화 | 4건 |
| `searchSiteScnscYmdListByMov?coCd=A420&movNo=…&siteNo=…` | 감시 중인 (영화, 극장)별 예매 가능 날짜 → 조회 우선순위 | 감시 쌍 수(최대 `DATE_LIST_MAX_PAIRS`=30) |

- 경로와 파라미터는 CGV 예매 페이지(`/cnm/movieBook`) 프론트 코드에서 확인했습니다. 프론트 코드상 Turnstile 처리가 붙은 요청은 `searchSchByMov`·`searchMovScnInfo` 둘뿐이고 위 목록 요청에는 없습니다. `searchMovScnInfo`는 쓰지 않습니다.
- 빈도: `CATALOG_SYNC_TIMES`(기본 `06:10`, 최대 2개) + 시도 사이 최소 `CATALOG_MIN_GAP_HOURS`(기본 6시간, 4 미만 불가). 카탈로그가 비어 있을 때만 시작 직후 1회 받습니다.
- 목록 요청도 회차 조회와 같은 최소 간격·시간당 상한·차단 백오프를 따르고, `crawl_metrics.endpoint`로 따로 집계됩니다.
- 새 영화는 자동 추가, 목록에서 빠진 영화·극장은 비활성(이력 유지). 비활성 영화만 고른 규칙은 만료 후 알림.
- 실패하면 마지막 성공 목록을 그대로 쓰고, 2회 연속 실패하면 관리자 경고.
- 첫 성공 동기화는 기준선입니다. 그 뒤 특별관 목록에 처음 나타난 영화가 "새 특별관 영화"(알림 on/off는 사용자별).

### 다른 극장 회차가 섞여 오는 경우

CGV 극장 목록에서 `0013 용산아이파크몰`과 `P013 씨네드쉐프 용산`은 별개 극장입니다. 그런데 오디세이를 `siteNo=0013`으로 조회하면 P013 회차만 돌아옵니다(듄-파트 3을 같은 0013으로 조회하면 0013 회차가 옴).
→ 회차 응답의 `siteNo`가 요청 극장과 다른 행은 버리고, 극장 이름·코드는 바꾸지 않습니다. 요청 극장 회차가 하나도 없으면 "아직 그 극장 회차 없음"이라는 **정상 대기 상태**로 보고 규칙은 "감시 중"을 유지하며 경고도 보내지 않습니다(관리자 통계의 `other_site_only_targets`에 참고로만 표시). 나중에 요청 극장 회차가 생기면 평소처럼 오픈 알림이 갑니다.

관리자 경고는 규칙이 고른 극장이 **CGV 극장 목록에 없거나 비활성**일 때만 하루 1회 보냅니다.

## 환경변수

`.env.example`에 전부 있습니다. 중요한 것만:

| 이름 | 기본값 | 설명 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | 봇 토큰 (커밋 금지) |
| `ADMIN_TELEGRAM_IDS` | — | 관리자 텔레그램 ID, 쉼표 구분. 차단·오류 경고를 받고 `/api/v1/admin/*`을 쓸 수 있음 |
| `DB_PATH` | `data/cgv_watcher.db` | 세 프로세스가 같은 값을 써야 함 |
| `CGV_REQUEST_MIN_INTERVAL_SEC` | 3 | 전체 요청 사이 최소 간격. 1.5 미만은 설정 거부 |
| `CGV_MAX_REQUESTS_PER_HOUR` | 120 | 전체 요청 수 상한(최근 1시간, 목록 요청 포함). 재시작해도 DB 기록으로 이어서 계산. 수요가 넘치면 우선순위 가중치 × 늦어진 정도 순으로 조회(hot 먼저, 나머지도 굶지 않음) |
| `CGV_INTERVAL_{HOT,WARM,COLD,FAR}_SEC` | 60/180/600/1800 | 우선순위별 조회 주기 |
| `WATCH_HORIZON_DAYS` | 21 | "오늘 이후 전부"·주말·요일 조건이 내다보는 일수 |
| `CGV_BLOCK_BACKOFF_BASE_SEC` | 1800 | 차단 감지 시 첫 대기. 다시 차단되면 2배씩, 최대 6시간 |
| `NOTIFY_BATCH_WINDOW_SEC` | 5 | 이 시간 안에 쌓인 알림을 한 메시지로 |
| `BOOKING_URL_TEMPLATE` | `https://cgv.co.kr/` | 알림의 예매 링크. `{movie_no}` `{theater_code}` `{date}` 사용 가능 |
| `CATALOG_SYNC_TIMES` | `06:10` | 카탈로그 동기화 시각(한국 시간), 최대 2개 (`06:10,18:10`) |
| `CATALOG_MIN_GAP_HOURS` | 6 | 동기화 시도 사이 최소 간격(4 미만 불가) |
| `SPECIAL_SYNC_TIMES` | `11:10,15:10,19:10` | 특별관 영화 목록만 추가로 받는 시각(본 동기화 포함 하루 최대 4회) |
| `DATE_SIGNAL_ENABLED` | true | 날짜 목록 신호 방식. false면 현행 방식(우선순위 회차 조회)만 |
| `CGV_SCHEDULE_MAX_PER_HOUR` | 60 | 회차 조회 전용 상한(전체 상한 안에서 따로) |
| `DATE_SIGNAL_MIN_INTERVAL_MIN` | 5 | 쌍별 날짜 목록 확인 최소 간격(3 미만 불가) |
| `DATE_SIGNAL_BUDGET_PER_HOUR` | 60 | 날짜 목록 확인 최대 요청/시간 (쌍이 많으면 간격이 늘어남) |
| `SWEEP_INTERVAL_SEC` | 1800 | 공개된 날짜 전체 점검 간격 |
| `DATE_LIST_MAX_PAIRS` | 30 | (신호 방식이 꺼졌을 때) 하루 1회 날짜 목록을 받을 쌍 최대 수 |
| `APNS_*`, `WEBPUSH_*`, `VAPID_*` | 꺼짐 | 3단계·2단계에서 설정. `VAPID_SUBJECT`는 `mailto:주소` 형식 |
| `WEB_BASE_URL` | — | 웹 앱 주소(HTTPS). 있으면 봇 `/link` 답장에 원탭 로그인 링크(같은 코드, 5분, 1회용) |

## 감지 방식

- **조회 대상**: 활성 규칙을 모두 합친 (영화, 극장, 날짜) 집합. 같은 대상은 한 번만 조회. 지난 날짜, 그리고 "첫 오픈만" 규칙이 원하는 상영관이 이미 모두 열린 대상은 뺍니다.
- **우선순위**: 그 (영화, 극장)에서 일정이 공개된 가장 먼 날짜(회차 스냅샷 + 하루 1회 받는 예매 가능 날짜 목록)의 다음 1~2일은 hot(60초), 이미 일정이 공개된 날짜와 공개 범위 안의 빈 날은 cold(600초), 정보가 없는 조합은 오늘부터 거리로 warm/cold/far. 변화 없는 조회가 이어지면 최대 2배까지 늘립니다. 전체 속도 상한은 별도로 강제합니다(수요가 상한을 넘으면 모든 대상이 같이 늦어짐).
- **판정**: 회차 필드(`tcscnsGradCd`, `sascnsGradCd`, `movkndDsplNm`, `frSeatCnt`, `salEndTm` 등)로만 판단합니다. 잔여석이 있고 판매 마감 전이면 "열림".
- **이벤트**: 상영관 종류별로 "열린 회차 없음 → 있음"이면 `opened`, 이미 열린 종류에 처음 보는 회차가 열리면 `new_showtime`. 이벤트는 고유 키로 DB에 남아 재시작해도 다시 보내지 않습니다.
- **알림 방식**: 규칙마다 "조합별 첫 오픈만"(once) 또는 "새 회차마다"(every). 규칙을 새로 만들면 이미 열려 있는 회차를 바로 알려 줍니다.
- **차단**: 403·429·503·Cloudflare 챌린지는 "차단"으로 보고 모든 조회를 멈춥니다(30분 → 1시간 → … 최대 6시간). 연속 오류 5회도 차단 의심으로 같은 처리. 관리자에게 텔레그램 경고만 보내고 우회는 하지 않습니다.

### 날짜 목록 신호 방식 (회차 조회 줄이기)

회차 조회(`searchSchByMov`)는 CGV 프론트 코드상 Turnstile 처리가 붙은 요청이라 가장 아껴 쓴다.

- 감시 중인 (영화, 극장)마다 날짜 목록(`searchSiteScnscYmdListByMov`)을 `max(5분, 쌍 수 × 1분)` 간격으로 확인한다(날짜 목록 예산 최대 60건/시간).
- 목록에 **새 날짜가 생기면 그 날짜만 즉시 회차 조회**(trigger). 공개 전 날짜는 회차 조회하지 않는다.
- 이미 공개된 날짜는 30분마다 **전체 점검**(sweep) — 일반관이 먼저 열리고 특별관이 나중에 추가되는 경우, 새 회차 추가 대비.
  단 원하는 특별관(IMAX/SCREENX/4DX/DOLBY)이 그 영화의 CGV 특별관 목록에 없으면 점검하지 않는다(목록은 하루 4회 갱신: 06:10 본 동기화 + 11:10·15:10·19:10).
- **섞임**: 날짜 목록에 같은 건물의 다른 극장 날짜가 섞이는 경우가 있다(확인: 오디세이 × 0013 목록 = P013 목록, 0013 회차는 0건). 목록에 있는 날짜를 조회했는데 다른 극장 회차만 오거나, 새로 뜬 날짜 2곳 이상이 빈 응답이면 그 쌍은 24시간 동안 신호를 믿지 않고 현행 방식으로 처리한다.
- **현행 방식으로 자동 전환**: 날짜 목록 요청 실패(관리자 경고), 정보가 오래됨, 섞임. 복구되면 신호 방식으로 돌아온다.
- 상한: 전체 120건/시간, 그중 회차 조회 60건/시간. **상한은 최대치일 뿐** 실제 요청량은 위 간격으로 정해진다(3쌍이면 약 36 + 점검분).
- 운영 관측 기록(`observations`): 날짜 목록 변화, 특별관 목록 변화, 오픈 감지 경로와 '목록에 뜬 뒤 감지까지' 시간, 섞임·전환·복구.
  1~2주 뒤 `python -m backend.tools.observations_report`로 요약하고, `python -m backend.tools.sim_datelist`의 가정과 비교한다.

### 상영관 종류 분류

`tcscnsGradCd`(상영관 기술 등급) → `movkndDsplNm`(포맷 표시명) → `sascnsGradCd`(판매 등급) 순으로 봅니다. 코드표와 근거는 `backend/core/screens.py`에 있습니다.

| 판정 근거 | 값 → 종류 | 검증 |
|---|---|---|
| `tcscnsGradCd` | 03 → IMAX, 02 → 4DX | **실제 응답** (0013 IMAX관 / 4DX관, 듄-파트 3 12/16) |
| `tcscnsGradCd` | 04 → SCREENX | 프론트 정의만 |
| `movkndDsplNm` | `IMAX…` → IMAX, `4DX…`·`ULTRA 4DX…` → 4DX | `IMAX LASER 2D`, `4DX 2D` 실제 확인 |
| `movkndDsplNm` | `SCREENX…` → SCREENX | `SCREENX 2D` 실제 확인 (0059 6관[SCREENX], 등급 08 프리미엄관) |
| `movkndDsplNm` | `DOLBY…` → DOLBY | 미검증 |
| `sascnsGradCd` | 05 → TEMPUR | 실제 확인 (P013) |
| `sascnsGradCd` | 03 GOLD CLASS, 06 CINE de CHEF, 07 CINE&FORET, 08 PREMIUM, 09 PRIVATE, 24 SUITE | 프론트 정의만 |
| 그 외 | 셋 다 일반(01, 2D) → 일반, 판단 불가 → 기타(관리자 경고, 어떤 규칙에도 안 걸림) | |

기술 포맷이 판매 등급보다 우선합니다: 등급 08 "프리미엄관"인 SCREENX관은 SCREENX. `movkndCd` 숫자는 쓰지 않습니다(실제 응답에서 08이 "4DX 2D"였고, 영화 필터 코드 08은 SCREENX라 체계가 다름). 관측된 조합은 `GET /api/v1/admin/screen-grades`로 볼 수 있습니다.

## API 요약 (`/api/v1`, 전부 `Authorization: Bearer <토큰>` 필요)

| 분류 | 경로 |
|---|---|
| 인증 | `POST /auth/exchange`(코드→토큰, 토큰 불필요), `GET /auth/me`, `POST /auth/logout`, `PATCH /me`(새 영화 알림 on/off) |
| 카탈로그(읽기 전용) | `GET /catalog/movies?q=&special=IMAX`, `GET /catalog/regions`, `GET /catalog/theaters?region=01&q=`, `GET /catalog/theaters/{code}/screens`, `GET /catalog/screen-types`(검증 여부 포함) |
| 규칙 | `GET/POST /rules`, `GET/PATCH/DELETE /rules/{id}` (`PATCH {"status":"paused"}`로 일시 중지) |
| 채널 | `GET/POST /channels`, `PATCH /channels/{id}`(on/off), `DELETE /channels/{id}`, `GET /channels/webpush/vapid-public-key` |
| 알림 | `GET /notifications`(이력, 채널별 발송 상태), `POST /notifications/test` |
| 관리자 | `GET /admin/stats`(요청 종류별 수·오류율·차단·감지 지연·카탈로그 동기화 이력·다른 극장 회차만 온 대상), `GET /admin/screen-grades` |

자세한 스키마는 api 실행 후 `/docs`.

## 기존 서버에서 갈아타기 (알림 공백 없이)

전제: 같은 봇 토큰으로 **폴링하는 프로세스는 하나만** 있어야 합니다(둘이면 409 Conflict). 새 worker는 폴링하지 않고 `sendMessage`만 쓰므로 기존 서버와 동시에 떠 있어도 충돌하지 않습니다.

참고: 기존 `crawler.py`는 감시 대상이 하나라도 있으면 `KeyError`로 크롤러 태스크가 죽어(0단계 확인) 실제로는 알림이 나가지 않는 상태입니다.

1. 기존 서버가 도는 곳에서 DB를 복사해 둡니다: `cp data/user_data.db data/user_data.backup.db`
2. 새 백엔드 설치, `.env`에 `ADMIN_TELEGRAM_IDS` 추가.
3. worker를 띄워 카탈로그 동기화가 끝나게 한 뒤(이관은 CGV 목록과 대조하므로 카탈로그가 필요), 이관 미리보기 → 반영:
   ```bash
   backend/.venv/bin/python -m backend.scripts.migrate_legacy --legacy data/user_data.db
   backend/.venv/bin/python -m backend.scripts.migrate_legacy --legacy data/user_data.db --apply
   ```
   지난 날짜, 텔레그램 ID 없는 iOS 등록은 건너뜁니다. 영화·극장 코드는 CGV 목록과 대조해 **맞으면 그대로, 안 맞으면 규칙을 "확인 필요"로** 만들어 감시하지 않습니다(코드·이름을 조용히 바꾸지 않음). 예전 "2D" 조건은 "일반"으로 옮기고 경고를 표시합니다.
4. **worker와 api를 먼저 띄웁니다** (기존 서버는 그대로, 3번에서 이미 worker를 띄웠다면 그대로). 이때부터 새 시스템이 감시·알림을 합니다. 로그에 `조회 … → ok`가 나오는지, `/api/v1/admin/stats`에 차단이 없는지 확인합니다.
5. 기존 서버(`python main.py`)를 끄고 **바로** `python -m backend.bot`을 띄웁니다. 봇 명령이 몇 초 응답하지 않을 뿐, 알림은 worker가 계속 보냅니다.
6. 텔레그램에서 `/start`, `/list`로 이관된 규칙을 확인합니다. 예전 봇의 하단 버튼을 누르면 새 위저드로 안내됩니다.
7. 되돌리기: 새 bot을 끄고 기존 `main.py`를 다시 띄우면 됩니다(기존 DB는 읽기만 했으므로 그대로).

## 알려진 한계 (확인하지 못한 것)

- 예매 딥링크: 기존 링크 `m.cgv.co.kr/Schedule/?tc=…&d=…`는 cgv.co.kr 메인으로 리다이렉트됩니다(2026-12-05 확인). 극장·날짜까지 바로 여는 새 링크 형식은 확인하지 못해 기본값을 메인 페이지로 두었습니다.
- DOLBY와 프리미엄관(GOLD CLASS, SUITE 등)의 실제 회차 응답 값. SCREENX관의 `tcscnsGradCd`(04로 추정)도 실제 행으로는 미확인.
- 0013 오디세이 응답에 P013 회차만 오는 이유(같은 건물의 별도 극장이라 그런 것으로 추정).
- APNs·웹 푸시는 코드와 단위 테스트만 있고 실제 발송은 3단계·2단계에서 확인합니다.
