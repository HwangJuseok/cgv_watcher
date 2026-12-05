---
version: 1
slug: "web-src-app-tsx"
primary_target: "web/src/App.tsx"
related_targets: []
---

# 웹 앱 (PWA) — 규칙·열린 회차·알림 내역·설정

## 범위와 모드
- 모드: Operate. 아이폰 홈 화면 PWA가 주 무대(390×844), 데스크톱은 가끔(최대 폭 680 1열).
- 사용자: 운영자 본인 + 지인 몇 명. 텔레그램 /link 코드로 로그인.
- 할 일: 열린 회차 확인 후 CGV로 넘어가기, 감시 규칙 만들기·고치기, 알림 내역 보기, 채널 설정.
- 제약: CGV 로고·브랜드 금지, 좌석처럼 보이는 격자 금지, 주황은 열림 전용, 상태는 색+모양+글자.

## 승인된 방향 시안
- .impeccable/mocks/direction/rules.html, rules-dark.html, open-now.html, open-now-dark.html (2026-12-05 사용자가 '주간 예보 띠' 방향과 세 가지 조정을 승인, 이후 DESIGN.md 승인)
- 출시본 캡처: design/screenshots/ (web/scripts/shots.py)

## Direction contract
THESIS: 규칙마다 날씨 주간 예보처럼 7일 단위 날짜 띠를 깔고 열린 날만 주황으로 칠한다. 카드 그리드·대시보드 숫자 틀·극장 테마를 거부한다.
OWN-WORLD: 회녹 바탕(#EEF1EC/#111715), 짙은 청록 머리 띠(#2D5B53/#1B3A35), 열림 전용 주황(#B65008/#FF9F43), 빗금 '아직' 칸, 시스템 글꼴과 고정 폭 숫자, 구분선으로 나뉜 행, 그림자·카드 없음.
STORY: 들어오면 몇 개 규칙이 열렸는지 보고, 열린 날의 회차 시각을 큰 숫자로 읽고, 열림 띠나 'CGV에서 예매' 링크로 CGV에 넘어간다(딥링크 확정 전까지 시각은 링크가 아님). 규칙은 단계형으로 한 손에 만든다.
FIRST VIEWPORT: 청록 머리 띠(제목 34, "n개 규칙에서 예매가 열렸어요" 링크, 마지막 확인 시각) 아래 규칙 행: 영화명·상태, 극장·조건, 주 선택 버튼, 7칸 날짜 띠(46px 칸), 가장 이른 열린 날 하루의 회차 시각(묶음 첫 회차 28px, 나머지 20px, 줄바꿈), 나머지 날은 'n일 더 보기'로 접음. 모든 규칙 띠는 같은 주로 열린다. 하단 탭 규칙·알림 내역·설정, 규칙 만들기 버튼은 머리 띠 오른쪽 위.
FORM: 주간 예보 띠 — 제 후보 목록 3번(주사위 배정), seed: seed:a25de79756467a7b. 사용자 조정: 7일 단위, 열림 띠(공항 안내 띠 규율), 색+모양+글자.
SIGNATURE: 새로 열린 날 칸이 아래에서 위로 차오르며 주황으로 채워진다(200ms, 동작 줄이기 시 즉시).
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
