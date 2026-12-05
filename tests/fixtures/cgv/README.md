# CGV 응답 fixture

2026-12-05 수집. 로그인하지 않은 공개 응답이라 쿠키·개인정보 없음.

## 회차 (searchSchByMov)

| 파일 | 요청 | 비고 |
|---|---|---|
| `searchSchByMov_odyssey_0013_20261206_2d_only.json` | `siteNo=0013&scnYmd=20261206&movNo=30001323` | 0013(용산아이파크몰)으로 요청했지만 3회차 모두 `siteNo=P013`(씨네드쉐프 용산), `sascnsGradNm=TEMPUR CINEMA`, `movkndDsplNm=2D` |
| `searchSchByMov_empty_data.json` | `movNo=30001192&siteNo=0059&scnYmd=20261206` | `statusCode=0`, `data=[]` |
| `searchSchByMov_dune3_0013_20261216_imax_4dx.json` | `siteNo=0013&scnYmd=20261216&movNo=30001790` | 16회차, 모두 `siteNo=0013`. IMAX관 `tcscnsGradCd=03 movkndDsplNm=IMAX LASER 2D`, 4DX관 `tcscnsGradCd=02 movkndDsplNm=4DX 2D`, 일반관 `01 / 2D` |

## 카탈로그 목록

| 파일 | 요청 (`https://cgv.co.kr/api/v1/booking/…`) | 비고 |
|---|---|---|
| `searchRegnList_20261205.json` | `searchRegnList?coCd=A420` | 지역 9, 극장 171. `0013 용산아이파크몰`과 `P013 씨네드쉐프 용산`이 별도 |
| `searchAtktTopPostrList_all_20261205.json` | `searchAtktTopPostrList?coCd=A420&movNm=&div=&attrCd=` | 영화 99편 |
| `searchAtktTopPostrList_imax_20261205.json` | 같은 요청 `div=CUST_EXPO_MOVTYP_CD&attrCd=04` | IMAX 상영 영화 5편 |
| `searchSscnsCdList_20261205.json` | `searchSscnsCdList?coCd=A420` | 특별관 코드 목록(참고용, 동기화에는 사용 안 함) |
| `searchSiteScnscYmdListByMov_dune3_0013_20261205.json` | `searchSiteScnscYmdListByMov?coCd=A420&movNo=30001790&siteNo=0013` | 예매 가능 날짜 (우선순위 계산에 사용) |

## 시험 운영에서 관측한 값 (원본 JSON은 저장하지 않음)

| 요청 | siteNo/siteNm | sascnsGradCd | sascnsGradNm | movkndDsplNm | scnsNm |
|---|---|---|---|---|---|
| movNo=30001192, siteNo=0059, scnYmd=20261211 | 0059 / CGV 영등포타임스퀘어 | 08 | 프리미엄관 | SCREENX 2D | 6관[SCREENX] (리클라이너,Laser) |
