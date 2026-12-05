# CGV 응답 fixture

2026-12-05 수집. 쿠키·개인정보 없음(로그인하지 않은 공개 상영 스케줄 응답).

| 파일 | 요청 | 비고 |
|---|---|---|
| `searchSchByMov_odyssey_0013_20261206_2d_only.json` | `GET https://cgv.co.kr/api/v1/booking/searchSchByMov?coCd=A420&siteNo=0013&scnYmd=20261206&movNo=30001323&rtctlScopCd=08` | 요청한 siteNo는 `0013`이지만 응답 `siteNo`는 `P013`(씨네드쉐프 용산). 3회차 모두 `movkndDsplNm=2D`, `sascnsGradNm=TEMPUR CINEMA` |
| `searchSchByMov_empty_data.json` | 같은 엔드포인트, `movNo=30001192&siteNo=0059&scnYmd=20261206` | `statusCode=0`, `data=[]` (상영 없음) |

IMAX·ScreenX 회차가 포함된 응답 샘플은 아직 확보하지 못했다.

## 시험 운영에서 관측한 값 (원본 JSON은 저장하지 않음)

2026-12-05 1단계 worker 시험 운영 중 `searchSchByMov` 응답에서 DB 스냅샷으로 남은 값.
`tests/test_parsing.py::test_classification_real_screenx_premium_grade`가 이 값을 쓴다.

| 요청 | siteNo/siteNm | sascnsGradCd | sascnsGradNm | movkndDsplNm | scnsNm |
|---|---|---|---|---|---|
| movNo=30001192, siteNo=0059, scnYmd=20261211 | 0059 / CGV 영등포타임스퀘어 | 08 | 프리미엄관 | SCREENX 2D | 6관[SCREENX] (리클라이너,Laser) |

IMAX·4DX 회차 샘플은 아직 없다.
