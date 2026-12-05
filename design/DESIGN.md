---
name: CGV 특별관 감시
description: 주간 예보 띠 — 규칙마다 7일 날짜 띠를 깔고 예매가 열린 날만 주황으로 칠한다
colors:
  ground: "#EEF1EC"
  ground-dark: "#111715"
  surface: "#F8FAF7"
  surface-dark: "#18201D"
  ink: "#18211E"
  ink-dark: "#E7EEEA"
  ink-2: "#4E5D57"
  ink-2-dark: "#9DB0A8"
  hairline: "#D5DDD8"
  hairline-dark: "#26312D"
  shell: "#2D5B53"
  shell-dark: "#1B3A35"
  shell-ink: "#F3F6F2"
  shell-ink-dark: "#E7EEEA"
  select: "#2D5B53"
  select-dark: "#7FC2B3"
  on-select: "#FFFFFF"
  on-select-dark: "#0E1F1B"
  open: "#B65008"
  open-dark: "#FF9F43"
  on-open: "#FFFFFF"
  on-open-dark: "#1A1206"
  open-text: "#A8480A"
  open-text-dark: "#FFB067"
  listed: "#6F857C"
  listed-dark: "#6A837B"
  wait: "#7D8E87"
  wait-dark: "#6B7F78"
  danger: "#B3261E"
  danger-dark: "#F2948C"
typography:
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "2.125rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  time-lg:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "2.5rem"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "-0.02em"
    fontFeature: "tnum"
  time:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.12
    fontFeature: "tnum"
  time-rest:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.15
    letterSpacing: "-0.01em"
    fontFeature: "tnum"
  heading:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "1.125rem"
    fontWeight: 650
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "tnum"
  sub:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
  cell:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 700
  min:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', system-ui, 'Malgun Gothic', sans-serif"
    fontSize: "0.6875rem"
    fontWeight: 400
rounded:
  cell: "8px"
  field: "10px"
  control: "12px"
  sheet: "14px"
  chip: "999px"
spacing:
  "1": "4px"
  "2": "8px"
  "3": "12px"
  "4": "16px"
  "5": "20px"
  "6": "24px"
  "7": "32px"
  "8": "40px"
components:
  button-primary:
    backgroundColor: "{colors.select}"
    textColor: "{colors.on-select}"
    rounded: "{rounded.control}"
    padding: "0 20px"
    height: "44px"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0 20px"
    height: "44px"
  week-button:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.chip}"
    padding: "0 12px"
    height: "44px"
  day-cell-open:
    backgroundColor: "{colors.open}"
    textColor: "{colors.on-open}"
    typography: "{typography.cell}"
    rounded: "{rounded.cell}"
    height: "44px"
  open-band:
    backgroundColor: "{colors.open}"
    textColor: "{colors.on-open}"
    typography: "{typography.time-lg}"
    padding: "12px 20px"
    height: "76px"
  open-band-past:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    padding: "12px 20px"
    height: "76px"
  search-field:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0 12px"
    height: "48px"
  tab-bar:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink-2}"
    height: "57px"
---

# 디자인 방향: 주간 예보 띠

> 상태: **출시본 기준**. 2026-12-05 사용자 승인 후 2단계 웹 앱(PWA)을 만들고 critique·polish를 거친 실제 코드(`web/src/styles/*.css`, `web/src/components/*`, `web/src/pages/*`)와 캡처(`design/screenshots/*.png` 19장)에서 다시 적었다. 계획과 출시본이 다른 곳은 출시본을 따르고 그 사실을 적었다.
> 적용 범위: 웹(PWA, 2단계)과 iOS 앱(3단계). 색·글자·간격·상태 표현은 공유하고, iOS는 플랫폼 관례를 따른다.
> 토큰 원본: `design/tokens.json` → `web/scripts/build-tokens.mjs` → `web/src/styles/tokens.css`(자동 생성). 위 frontmatter는 같은 값을 기계가 읽는 형태로 옮긴 것이고, 값이 다르면 `tokens.json`이 맞다.

## 1. 한 줄 방향

**규칙마다 날씨 주간 예보처럼 날짜 띠를 깔고, 예매가 열린 날만 주황으로 칠한 뒤 열린 회차 시각을 기온처럼 크게 보여 준다.**
"지금 무엇이 열렸는지"는 띠의 주황 칸과 큰 시각 숫자로, "아직 기다리는 중"은 비어 있는 칸으로 한눈에 읽힌다.

## 2. 어떻게 정했나

- Impeccable 방향 배정: 사용자 세계에서 뽑은 후보 7개(좌석 배치도, 상영 시간표, **주간 예보 띠**, 승차권 조회표, 지하철 사인, 티켓 오픈 포스터, 감열지 티켓) 중 주사위가 3번 "주간 예보 띠"를 배정. 사용자가 승인(2026-12-05).
- 사용자 조정 4가지
  1. 21일 띠를 한 줄에 몰지 않는다 → **7일 단위 주(週)** 로 나누고 가로 스와이프. 회차 시각은 줄바꿈되게.
  2. "지금 열린 회차"와 알림 내역은 **공항 안내 띠 방식**: 열림에만 쓰는 강조색 하나 + 시각을 크게.
  3. 열림은 **색 + 모양 + 글자** 세 가지로 구분하고 다크 모드에서도 확실히 보이게.
  4. **좌석처럼 보이는 격자는 쓰지 않는다**(실제 좌석으로 오해 소지).
- 탈락 후보에서 가져온 규율(장식이 아니라 규칙)
  - 카세트 J-카드 → 회차 시각은 **고정 폭 숫자**(tabular)로 맞춘다.
  - 동인 카탈로그 → 표시 어휘 하나: **끝난 것 = 취소선**(지난 날 숫자, 만료 규칙 제목), 화면 어디서나 같다. 고른 것의 모양은 플랫폼 관례를 따른다: **여러 개 고르기 = 네모 체크, 하나 고르기 = 동그라미**(출시본에서 바뀜, 15장).
  - 오리엔티어링 지도 → **내 조건 층(청록)** 과 **CGV 상태 층(주황·회녹)** 을 다른 색 계열로 분리, 섞지 않는다.
  - 식물 도감 → 모든 규칙의 날짜 띠는 **같은 축척·같은 기준선·같은 주**. 위아래 규칙의 같은 날짜가 세로로 맞는다.
  - 서체 견본 → 위계는 **숫자 크기 대비로만**. 그림자·배지·장식 없음.
  - 공항 안내 띠(조정 2) → 강조색은 **한 의미(열림)에만**, 열린 회차 시각은 화면에서 가장 큰 글자.

## 3. 사용 장면과 밝기

아이폰을 한 손에 들고 출퇴근길 지하철이나 밤에 알림을 받은 직후 몇 초 확인하고 CGV로 넘어간다. 낮 실외와 어두운 방이 섞이므로 **라이트·다크 모두 1급**이며 시스템 설정(`prefers-color-scheme`)을 따른다. 다크 모드에서 열림 주황은 라이트보다 밝게 올려 대비를 더 확보한다. 출시본은 두 모드 모두 캡처로 확인했다.

## 4. 색

전략: **절제 + 머리 띠(shell)만 색을 진하게 쓴다.** 바탕은 회녹 기운의 중성색, 머리 띠는 짙은 청록, 주황은 열림 전용.

### 토큰

| 토큰 | 라이트 | 다크 | 쓰임 |
|---|---|---|---|
| `ground` | `#EEF1EC` | `#111715` | 화면 바탕, 하단 고정 버튼 줄 |
| `surface` | `#F8FAF7` | `#18201D` | 안내 띠, 설정 묶음 행, 지난 열림 띠, 입력칸, 하단 탭 |
| `ink` | `#18211E` | `#E7EEEA` | 본문, 제목, 시각 숫자 |
| `ink-2` | `#4E5D57` | `#9DB0A8` | 보조 글자(극장·조건·확인 시각·잔여석) |
| `hairline` | `#D5DDD8` | `#26312D` | 구분선, 보조 버튼·주 버튼 테두리 |
| `shell` | `#2D5B53` | `#1B3A35` | 최상위 화면의 머리 띠 |
| `shell-ink` | `#F3F6F2` | `#E7EEEA` | 머리 띠 위 글자·테두리 |
| `select` | `#2D5B53` | `#7FC2B3` | **내 조건 층**: 체크·라디오, 켜진 스위치, 주요 버튼, 링크, 선택된 탭, 포커스 링 |
| `on-select` | `#FFFFFF` | `#0E1F1B` | `select` 채움 위 글자·체크 표시 |
| `open` | `#B65008` | `#FF9F43` | **열림 전용**: 열린 날 칸, 지금 열린 회차 띠, 규칙 상태 점 |
| `on-open` | `#FFFFFF` | `#1A1206` | 열림 칸·띠 위 글자 |
| `open-text` | `#A8480A` | `#FFB067` | 바탕 위에 쓰는 열림 글자("열림 n일", 주 버튼의 열린 날 수, "같은 날 …", 지난 띠의 시각) |
| `listed` | `#6F857C` | `#6A837B` | 일정은 공개됐지만 원하는 상영관은 아직(빗금) |
| `wait` | `#7D8E87` | `#6B7F78` | 대기 칸 테두리, 꺼진 스위치 바탕, 체크 상자 테두리 |
| `danger` | `#B3261E` | `#F2948C` | 차단·오류·삭제·발송 실패 (주황과 다른 빨강 계열) |

### 명암비 (계산값, WCAG)

라이트 `open`은 처음 `#C2560A`(칸 안 흰 글자 4.54:1, 기준선에 너무 붙음)에서 `#B65008`로 조정했다(2026-12-05 승인 조건). 칸 안 "열림" 글자는 글자 기준 4.5:1을 넘고, 칸 자체는 UI 기준 3:1을 넘는다. 표의 앞 아홉 줄은 승인 당시 값이고 출시본 토큰도 같다. 뒤 다섯 줄은 출시본에서 새로 쓰인 조합을 같은 방식으로 계산해 더했다.

| 조합 | 라이트 | 다크 | 기준 |
|---|---|---|---|
| 본문 `ink`/`ground` | 14.45 | 15.40 | 4.5 |
| 보조 `ink-2`/`ground` | 6.09 | 7.96 | 4.5 |
| 머리 띠 글자 `shell-ink`/`shell` | 7.05 | 10.46 | 4.5 |
| 열림 칸 안 글자 `on-open`/`open` (굵게 700) | 5.07 | 9.08 | 4.5 |
| 열림 글자 `open-text`/`ground` | 5.12 | 10.07 | 4.5 |
| 열림 칸 `open`/`ground` | 4.45 | **8.89** | 3 (UI) |
| 아직 칸 `listed`/`ground` | 3.46 | 4.45 | 3 (UI) |
| 대기 테두리 `wait`/`ground` | 3.03 | 4.26 | 3 (UI) |
| 선택 `select`/`ground` | 6.74 | 8.87 | 3 (UI) |
| 주요 버튼 글자 `on-select`/`select` | 7.68 | 8.35 | 4.5 |
| 지난 띠 시각 `open-text`/`surface` | 5.56 | 9.23 | 4.5 |
| 보조 글자 `ink-2`/`surface` | 6.61 | 7.29 | 4.5 |
| 실패 이유 `danger`/`ground` | 5.74 | 8.11 | 4.5 |
| 체크 상자 테두리 `wait`/`surface` | 3.28 | 3.90 | 3 (UI) |

### 쓰임 규칙

- **주황(`open`)은 "예매 열림" 하나에만.** 버튼·링크·선택·장식에 쓰지 않는다. 화면에 주황이 보이면 그건 무조건 열린 회차다.
- **주황 바탕 = 지금 열린 회차.** 알림 내역처럼 지나간 열림은 주황 바탕을 깔지 않고 시각만 `open-text`로 쓴다(지난 띠, 9장).
- 버튼·스위치·체크·링크는 청록(`select`). "CGV에서 예매 →" 링크도 청록이다. CGV에서 온 상태(열림·아직·대기)와 사용자가 고른 조건이 색으로 섞이지 않는다.
- 빨강(`danger`)은 차단·오류·삭제·발송 실패에만. 주황과 혼동되지 않도록 명도·채도를 떨어뜨린다.
- 보조 글자는 회색이 아니라 바탕 색조(회녹)에서 뽑는다. 머리 띠 위 보조 글자는 `shell-ink`를 `shell` 쪽으로 섞어(82~85%) 쓴다.
- CGV 로고·브랜드 색(빨강)을 쓰지 않는다. 보라 그라데이션·유리 효과·그림자 장식 없음.

## 5. 상태 어휘 (색 + 모양 + 글자)

모든 상태는 색 없이 흑백으로 봐도 구분돼야 한다.

### 날짜 칸 (예보 띠)

| 상태 | 모양 | 글자 | 색 | 스크린리더 |
|---|---|---|---|---|
| 열림 | 꽉 찬 칸 + 굵은 테두리(2.5px) | 칸 안에 "열림"(13px, 700) | `open` 채움, `on-open` 글자 | "12월 16일 수요일, 예매 열림, 회차 4개" |
| 일정 공개·아직 | 사선 빗금 칸(135°, 2px 선 / 7px 간격) | 칸 안에 "아직"(바탕색 받침) | `listed` 빗금 | "일정은 공개, 원하는 상영관은 아직" |
| 대기 | 테두리만(1.5px), 빈 칸 | 없음 | `wait` 테두리 | "아직 일정 없음" |
| 감시 안 함 | 칸 테두리 없음, 날짜 흐리게(70%) | 없음 | `ink-2` | "감시하지 않는 날" (예: 주말만 규칙의 평일) |
| 지난 날 | 날짜 숫자 취소선, 칸 테두리 없음 | 없음 | `ink-2` | "지난 날" |
| 오늘 | 날짜 숫자 둘레 2px 고리 | (읽기용 "오늘") | `select` | "…, 오늘, …" |
| 고른 날 | 칸 바깥 이중 고리(바탕 2px + `ink` 2px) | — | `ink` | 버튼 `aria-pressed` |

- **검증 안 됨: 빗금 '아직' 칸.** 코드에는 있으나 개발 데이터에 이 상태가 없어 출시본 캡처로 확인하지 못했다(빈 규칙 화면의 견본 띠에만 그려진다).

### 규칙 상태

| 상태 | 모양 | 글자 |
|---|---|---|
| 일부 오픈 | 꽉 찬 원 10px (`open`) | "열림 n일" (`open-text`) |
| 감시 중 | 빈 원 10px (`ink-2` 1.5px 테두리) | "감시 중" |
| 일시 중지 | 두 줄 막대 아이콘 | "일시 중지" (제목·조건도 `ink-2`로 흐림, 띠 숨김) |
| 만료 | 규칙 제목 취소선 | "만료" + 만료 사유 줄 (띠 숨김) |
| 차단 대기 | 경고 삼각형 (`danger`) | "CGV 응답 대기 · HH:MM 재개" |
| 확인 필요 | 물음표 원 (`danger`) | "확인 필요" + 이유 줄 |

## 6. 글자

- 글꼴: **시스템 글꼴**. 아이폰·맥에서 SF Pro + Apple SD Gothic Neo, 그 외 `system-ui, "Malgun Gothic", sans-serif`. 웹 폰트를 받지 않는다(첫 화면이 빨라야 하고, 운영 화면은 익숙한 글꼴이 맞다).
  - CSS: `font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", system-ui, "Malgun Gothic", sans-serif;`
- 숫자: 시각·날짜·개수는 모두 **고정 폭 숫자**. 출시본은 `body` 전체에 `font-variant-numeric: tabular-nums;`를 건다(iOS: `.monospacedDigit()`).
- **한글 줄바꿈은 어절 단위**: `body`에 `word-break: keep-all; overflow-wrap: anywhere;`. 너무 긴 이름만 넘칠 때 끊는다.
- 크기는 rem 고정 단계(브라우저 글자 크기 설정을 따라 커짐):

| 역할 | 웹 | iOS 텍스트 스타일 | 굵기 |
|---|---|---|---|
| 화면 제목 | 2.125rem (34), 머리 띠에서는 **상한 52px** | Large Title | 700 |
| 열림 띠의 대표 시각 | 2.5rem (40) | 사용자 지정 40 (Dynamic Type 비례) | 700 |
| **묶음의 첫 회차 시각(규칙 목록)** | 1.75rem (28) | Title 1 + monospacedDigit | 700 |
| 같은 묶음의 나머지 회차 | 1.25rem (20) | Title 3 + monospacedDigit | 600 |
| 단계 질문(규칙 만들기) | 1.375rem (22) | Title 2 | 700 |
| 규칙 제목(영화명) | 1.125rem (18) | Headline | 650 |
| 본문 | 1.0625rem (17) | Body | 400 |
| 보조(극장·조건), 심야 날짜 '17일 새벽' | 0.875rem (14) | Subheadline | 400 / 650 |
| 작은 보조(확인 시각·묶음 머리글·발송 상태) | 0.8125rem (13) | Footnote | 400~650 |
| 칸 안 글자("열림"/"아직") | 0.8125rem (13) | Caption 1 | 700 |
| 최소(탭 글자 11, 요일·잔여석 12) | 0.6875rem (11) ~ 0.75rem (12) | Caption 2 | — |

- 칸 안 글자는 승인 문서의 12px/650에서 출시본 13px/700으로 바뀌었다(`tokens.json`의 `cell`).
- 탭 글자는 `min(11px 단계, 14px)`로 상한을 둔다. 아이콘이 함께 있어 뜻은 그대로 읽히고, 탭 높이를 고정할 수 있다.
- 글자 크기를 키우면(iOS Dynamic Type 접근성 크기, 브라우저 200%) 예보 띠는 **7칸 → 1주를 2줄(4+3칸)로 접는다**(컨테이너 폭 16em 이하). 주 버튼과 시각은 줄바꿈되고 잘리지 않는다. `rules-bigtext-light.png`로 확인.

### 심야 회차 표기

CGV는 다음 날 00:05를 `2405`처럼 준다. **모든 화면에서 `00:05 17일 새벽` 한 가지로 쓴다.** 시각 뒤 같은 줄에 14px 굵게(650) 붙이고, 위첨자로 올리지 않는다. 열림 띠의 대표 시각에서만 시각 아래 줄로 내린다. 상영표 날짜(띠 머리의 12/16 수)와 실제 날짜(17일 새벽)를 둘 다 글자로 남긴다.

## 7. 간격·레이아웃

- 4pt 단위: `4, 8, 12, 16, 20, 24, 32, 40`(`--space-1..8`). 화면 좌우 여백 20.
- 묶음 안은 촘촘히(4~8), 규칙 사이는 넉넉히(구분선 + 위아래 20). 제목 위 여백 > 아래 여백.
- 터치 영역 최소 44×44. 예보 띠 칸은 높이 44, 1주 7칸이 폭 390 기준 칸당 약 46px.
- **카드도 둥근 상자도 쌓지 않는다.** 규칙은 구분선으로 나뉜 행이다. 안내 띠와 설정 묶음도 **화면 폭 전체의 행 + 위아래 구분선**으로 그린다(`surface` 바탕, `hairline` 선). 설정 묶음 사이는 24, 묶음 제목은 13px `ink-2`.
- 탐색: 아래 탭 3개 **규칙 · 알림 내역 · 설정**. 탭 높이는 `--tabs-h: 57px`(위 여백 6 + 칸 50 + 선 1)로 고정하고, 규칙 만들기 하단 버튼 줄이 이 위에 붙는다. '규칙' 탭은 하위 화면(지금 열린 회차, 규칙 만들기·고치기)에서도 켜 둔다.
- **데스크톱도 같은 모양**: 최대 폭 680px 1열을 가운데 두고, 탭도 아래 그대로 둔다(상단 막대로 올리지 않는다). 승인 문서의 "데스크톱은 탭을 상단 막대로"에서 바뀐 출시본 결정이다. `rules-desktop-light.png`, `open-desktop-dark.png`로 확인.
- 아이폰 안전 영역(`env(safe-area-inset-*)`)을 머리 띠 위와 탭 아래에 더한다.

## 8. 시그니처: 주간 예보 띠

규칙 행 하나의 구조(출시본, `rules-light.png`):

```
어벤져스-둠스데이                         ● 열림 7일  ›   ← 머리 전체가 '고치기' 링크
용산아이파크몰 · 4DX · 오늘 이후 전부
확인 41분 전                                            ← 규칙별 마지막 확인
[이번 주] [다음 주] [2주 뒤 5] [3주 뒤 2]                ← 주 선택(열린 날 수), 넘치면 줄바꿈
 월   화   수   목   금   토   일                         ← 같은 축척, 모든 규칙에서 같은 열·같은 주
 14   15   16   17   18   19   20
[  ][  ][열림][열림][열림][열림][열림]
12/16 수   00:05 17일 새벽                              ← 가장 이른 열린 날 하루만, 첫 회차 28px
           잔여 4
열린 날 6일 더 보기                    CGV에서 예매 →
```

- 감시 기간을 7일씩 주로 나누고, 주 단위 가로 스와이프(scroll-snap) + 위의 주 선택 버튼으로 이동. 주 이름은 "이번 주 · 다음 주 · 2주 뒤 · 3주 뒤".
- **모든 규칙 띠가 같은 주로 열린다**(위아래 같은 날짜가 세로로 맞게). 고르는 법: 어느 규칙이든 열린 날이 있는 가장 이른 주. 없으면 이번 주. 단 이번 주에 남은 날이 이틀 이하면 다음 주(토요일에 지난 날만 가득한 띠를 피한다).
- 주 선택은 `aria-pressed` 버튼 묶음이다(탭 목록이 아님). 고른 주는 청록 테두리 두 겹(1px + 안쪽 1px)과 굵은 글자, 그 주의 열린 날 수는 `open-text` 굵은 숫자로(색 아닌 숫자로도 보이게). 버튼은 넘치면 줄바꿈해 고른 주가 화면 밖으로 숨지 않는다.
- 머리(제목 · 상태 · 꺾쇠) 전체가 그 규칙의 '고치기' 링크다. 아래에 규칙별로 "확인 n분 전"을 쓴다(일시 중지·만료·차단 규칙은 생략).
- **회차는 가장 이른 열린 날 하루만 펼친다.** 나머지는 "열린 날 n일 더 보기"로 접고, 펼치면 "접기". 열린 날 칸을 누르면 그 날만 보여 준다(다시 누르면 해제).
- 회차 시각: 고정 폭 숫자, 줄바꿈 허용(가로 간격 16, 세로 4), 아래 끝 맞춤. **묶음의 첫 회차만 28px 700, 나머지는 20px 600.** 잔여석은 시각 아래 12px "잔여 22". 같은 날 여러 영화·극장·상영관이면 묶음마다 "영화 · 극장 · 상영관" 머리 줄.
- **시각은 링크가 아니다.** 줄 끝의 'CGV에서 예매 →' 링크 하나만 있다(청록, 14px 650). 딥링크 형식이 확정되면 다시 정한다.
- 저장·중지·삭제 뒤 규칙 목록으로 돌아오면 머리 띠 아래 **한 줄 안내 띠**가 나온다. 새로고침하면 사라진다.

## 9. "지금 열린 회차"와 알림 내역: 열림 띠

공항 안내 띠 규율을 예보 세계 안에서 쓴다(`open-light.png`, `history-dark.png`).

```
12:01에 알아챈 회차                                      ← 알아챈 시각 머리글(13px, ink-2)
███ 15:00   ScreenX · 12/16 수                    → ███   ← open 채움, on-open 글자
███         어벤져스-둠스데이 · 영등포타임스퀘어            ███
    같은 날 18:15 · 21:30 · 00:50 17일 새벽                ← 이어지는 줄은 바탕 위 open-text
[ 16줄 더 보기 ]
```

- 열린 묶음(영화·극장·날짜·상영관)마다 띠 하나. 대표 시각(가장 이른 회차)을 화면에서 가장 큰 글자(40)로 왼쪽에. 띠 높이 최소 76, 띠 사이 2.
- 띠 오른쪽 화살표 = CGV로 이동. 띠 전체가 터치 영역(링크).
- **알아챈 시각(분 단위)으로 묶어 "12:01에 알아챈 회차" 머리글**을 단다(오늘이 아니면 날짜를 앞에). 최근 것이 위, 같은 때 알아챈 것은 날짜·시각 순.
- **처음 3줄만 보이고 나머지는 "n줄 더 보기"** 버튼으로 접는다(주황 띠가 벽이 되지 않게). 펼치면 "처음 3줄만 보기".
- 알림 내역: 열림 사건(예매 오픈·회차 추가·이미 열려 있던 회차)은 **지난 띠**(`tone=past`)로 그린다. 주황 바탕 없이 `surface` 바탕 + 위아래 구분선, **시각만 `open-text`**, 화살표는 `ink-2`. 나머지(새 특별관 영화·규칙 만료·테스트)는 바탕 위 일반 행. 날짜별 머리글(오늘·어제·12월 4일 (목)).
- 각 항목 아래 채널별 발송 상태를 글자로("12:00 텔레그램 보냄"). **실패하면 이유를 글자로**("텔레그램 실패 이유: …", `danger`) 그 아래 보여 주고(터치 기기에서도 보이게), **"설정에서 테스트 알림 보내기" 링크**를 건다.
- 띠가 많아도 시끄럽지 않게: 주황 외 다른 강조색을 같은 화면에 두지 않는다.

## 10. 화면별 적용

| 화면 | 핵심 |
|---|---|
| 코드 로그인 | 머리 띠(앱 이름 + 한 줄 소개) + 6자리 입력칸 하나(높이 68, 32px 굵게, 넓은 자간, 숫자 키패드), "텔레그램 봇에서 /link" 안내 |
| 규칙 목록 | 머리 띠에 제목·'규칙 만들기' 버튼, "n개 규칙에서 예매가 열렸어요" 링크(꺾쇠)와 마지막 확인 시각. 열린 규칙이 위, 그 아래 차단·확인 필요·감시 중·일시 중지·만료. 각 규칙에 예보 띠(8장) |
| 지금 열린 회차 | 규칙 목록 머리 띠의 요약 줄을 누르면 열림 띠 목록(9장). 뒤로 가기 + 큰 제목의 하위 화면 머리 |
| 규칙 추가·수정 | 단계형(영화 → 극장 → 상영관 → 날짜 → 시간·알림 → 확인). 현재 단계는 굵은 글자 + 청록 2px 밑줄. 영화·극장은 검색칸 + 목록, 지역은 알약 버튼(고른 것 청록 채움), 영화·극장·상영관은 **네모 체크 목록**, 날짜 조건은 **알약 라디오 묶음**. 하단 고정 버튼 줄(이전 / 다음 · 다음 단계 이름). 새 규칙은 **초안을 sessionStorage에 보관**하고, 돌아오면 "쓰던 규칙을 이어서 보여 드려요"와 '처음부터' 버튼을 보여 준다 |
| 알림 내역 | 지난 띠 + 일반 행, 날짜별 구분, 50개씩 "이전 알림 더 보기" |
| 설정 | 화면 폭 묶음 목록: 알림 받을 곳(채널 on/off), 알림 종류(새 특별관 영화 알림, 테스트 알림), 계정(로그아웃 `danger`). 아이폰 웹 푸시 안내(홈 화면에 추가해야 동작) |

빈 상태: 규칙이 없으면 "아직 감시 규칙이 없어요"와 함께 예보 띠 견본 한 줄(대기·열림·아직 칸)과 "규칙 만들기" 버튼. 오류·차단은 머리 띠 아래 한 줄 안내 띠(`danger` 아이콘 + 재개 예정 시각, 아래 선 2px `danger`). 불러오는 중은 규칙 행·띠 모양의 회색 자리 표시(맥박 1.4초).

## 11. 모션

- 상태가 바뀔 때만 움직인다. 150ms(색 전환) / 200ms(이동·채움), `ease-out` 또는 `cubic-bezier(0.16, 1, 0.3, 1)`.
- 한 가지 기억할 움직임(SIGNATURE): 새로 열린 날 칸이 **아래에서 위로 차오르며** 주황으로 채워진다(200ms, 한 번). 이번 방문 중 새로 열렸거나 15분 안에 감지된 날에만.
  - **검증 안 됨: 차오름 동작.** 코드에는 있고 정지 캡처만 있다. 움직이는 장면은 확인하지 못했다.
- 열림 띠가 "위에서 내려와 자리 잡는" 동작은 승인 문서에 있었으나 **출시본에 구현되지 않았다.** 띠는 움직이지 않는다.
- 주 스와이프는 스크롤 스냅 그대로, 주 버튼으로 옮길 때만 부드럽게 스크롤. 추가 연출 없음.
- 스위치 손잡이 이동 200ms, 버튼 바탕 전환 150ms.
- 동작 줄이기(Reduce Motion)에서는 모두 즉시 전환(차오름 대신 바로 채움, 스크롤도 즉시).

## 12. 아이콘

- 웹: 직접 그린 SVG 한 벌, 선 굵기 1.8, 둥근 끝, 24 그리드. 이모지·유니코드 기호를 아이콘으로 쓰지 않는다. 탭 아이콘 26, 줄 안 아이콘 16~22, 열림 띠 화살표 28.
- iOS: SF Symbols로 대응(`list.bullet`, `bell`, `gearshape`, `arrow.right`, `exclamationmark.triangle`, `questionmark.circle`, `pause`).

## 13. 접근성 확인 목록

출시본에서 확인한 것은 [x], 확인하지 못한 것은 [ ]로 둔다.

- [x] 모든 글자 4.5:1, UI 요소 3:1 (위 표, 계산값)
- [x] 상태는 색 없이도 모양·글자로 구분(열림 칸 "열림" 글자, 상태 점·고리·아이콘 + 글자)
- [x] 터치 영역 44×44 이상(버튼·주 버튼·칸·탭·링크 최소 높이 44)
- [x] 큰 글씨에서 띠 접힘·시각 줄바꿈, 머리 띠 제목 52px 상한, 탭 글자 14px 상한(`rules-bigtext-light.png`)
- [x] 다크 모드 주요 화면 캡처(규칙·지금 열린 회차·알림 내역·설정·로그인·날짜 단계)
- [x] 키보드 이동·포커스 표시(`select` 색 2px 링, 머리 띠 위에서는 `shell-ink`, 열림 띠 안에서는 `on-open` 3px 안쪽 링), 본문으로 건너뛰기, 스크린리더 라벨(날짜 칸 문장형)
- [x] 동작 줄이기 설정 존중(CSS 전역 규칙)
- [ ] 흑백 캡처로 상태 구분 재확인(빗금 '아직' 칸은 데이터가 없어 캡처 못 함)
- [ ] 웹 푸시 실제 도착(확인하지 못함)

## 14. 웹 ↔ iOS 토큰 공유

| 웹 (CSS 변수) | iOS (Asset Catalog 색 / 코드) |
|---|---|
| `--ground` | `Ground` (Any/Dark) — 시스템 배경 대신 사용 |
| `--surface` | `Surface` |
| `--ink`, `--ink-2` | `Ink`, `Ink2` (label/secondaryLabel 대신 사용, 대비 동일) |
| `--shell`, `--shell-ink` | `Shell`, `ShellInk` — 내비게이션 막대 배경 |
| `--select`, `--on-select` | 앱 Tint(AccentColor), `OnSelect` |
| `--open`, `--on-open`, `--open-text` | `Open`, `OnOpen`, `OpenText` |
| `--listed`, `--wait`, `--danger`, `--hairline` | 같은 이름 |
| 간격 `--space-1..8` (4~40) | `Spacing` 상수 |
| 글자 단계 `--font-*`, `--weight-*` | 텍스트 스타일(6장 표) + `.monospacedDigit()` |
| 모서리 `--radius-cell/chip/sheet` (8 / 999 / 14) | 같은 값 |
| 모션 `--motion-fast-ms/base-ms` (150 / 200) | 같은 값 |

토큰의 원본은 `design/tokens.json` 하나다. 웹 CSS 변수는 `web/scripts/build-tokens.mjs`로 생성한다(`npm run tokens`, `tokens.css`는 직접 고치지 않는다). iOS Asset Catalog 생성은 3단계에서 만든다. 버튼·입력칸의 12px, 날짜·요일 고르기와 시각 입력칸의 10px 모서리, 20px 나머지 회차 크기는 아직 토큰이 아니라 `app.css`에 직접 적혀 있다.

## 15. 모양과 컨트롤

출시본에서 굳어진 모양 규칙.

- **모서리**: 날짜 칸 8, 요일·날짜 고르기와 시각 입력칸 10, 버튼·검색칸·머리 띠 버튼 12, 로그인 입력칸 14, 주 버튼·지역·날짜 조건·고른 항목 알약은 완전히 둥글게(999). 열림 띠·안내 띠·설정 묶음은 **모서리 없이 화면 폭 전체**.
- **고르기 모양(플랫폼 관례)**: 여러 개 고르기 = **네모 체크**(24px, 모서리 7, 켜면 `select` 채움 + 체크). 하나 고르기 = **동그라미**(같은 크기, 켜면 가운데 점). 알약 묶음은 켜면 `select` 채움 + `on-select` 글자. 승인 문서의 "고른 것 = 동그라미"를 출시본에 맞춰 바꿨다.
- **버튼**: 주요 = `select` 채움, 보조 = `surface` + `hairline` 테두리, 삭제 = `danger` 글자 + 옅은 빨강 테두리. 모두 높이 44, 650 굵기. 쓸 수 없을 때 투명도 45%. 글자 링크 버튼은 `select` 600.
- **스위치**: 51×31, 꺼짐 `wait` / 켜짐 `select`, 손잡이 27px 흰색에 **그림자 대신 얇은 테두리**(`ink` 18% 섞은 1px). 옆에 상태 글자.
- **입력 포커스**: 테두리가 `select`로 바뀌고 안쪽 1px를 더해 2px처럼 보인다(빛번짐 없음).
- **그림자**: 장식 그림자는 없다. `box-shadow`는 고리 표시(오늘 날짜, 고른 날, 고른 주, 입력 포커스)에만 쓴다.

## 16. 하지 않는 것

- 좌석 배치도처럼 보이는 격자, 극장 테마(검정+빨강·금색, 필름·팝콘 아이콘), 포스터 카드 그리드
- 보라 그라데이션, 유리 효과, 장식용 그림자, 한쪽 세로 막대 강조
- 카드·둥근 상자로 목록이나 설정 묶음을 감싸기(행 + 구분선으로 그린다)
- 제목 위의 작은 라벨(eyebrow), 섹션 번호, 큰 숫자 + 작은 라벨 + 보조 통계의 대시보드 틀
- 주황을 열림 외 용도로 쓰기, 지나간 열림에 주황 바탕 깔기, 상태를 색으로만 구분하기
- 회차 시각마다 링크 걸기(딥링크 확정 전), 심야 회차를 위첨자나 '+1'로 쓰기
- 데스크톱에서 탭을 위로 옮기거나 여러 열로 펼치기
- CGV 로고·브랜드 요소
