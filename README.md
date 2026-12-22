# Trend Decoder

미국·한국 정규장 마감을 출처가 붙은 일별 해설로 발행하고, ECharts에서 미 재무부 10년물과 주요 정책 이벤트를 함께 보여주는 정적 사이트입니다.

## 매일 발행

Codex의 로컬 예약 작업은 서울 19:05에 AP·국내 장 마감 기사 등 공개 원문을 찾아 S&P 500·나스닥 종합·코스피·코스닥의 종가와 실제 거래일을 확인합니다. 확인된 값과 원문 링크로 자체 해설을 작성해 해당 날짜 파일을 추가합니다. 최신 날짜를 먼저 확인하고 빠진 발행일을 순서대로 보완합니다. 원문에서 확인할 수 있는 날짜만 기록합니다. 로컬 검색과 Git 푸시에는 PC와 Codex 앱이 켜져 있어야 합니다.

GitHub Actions는 기본 브랜치에 검증된 글이 들어오면 Pages를 자동 배포합니다. 매일 19:17 KST의 예약 실행은 미 재무부 금리와 연준·한국은행 공식 발표를 갱신합니다. 같은 날짜의 기존 금리와 같은 출처의 이벤트를 유지하면서 빠진 관측만 추가합니다. 출처 갱신이 지연될 때는 기존 데이터를 유지합니다.

| 위치 | 역할 |
|---|---|
| `content/reports/YYYY-MM-DD.json` | 시장별 거래일·종가를 설명한 문장과 원문 링크를 담은 일별 공개 해설 |
| `content/treasury-history.json` | 날짜별 미 재무부 10년물 원본 관측값 |
| `content/events.json` | 편집 이벤트 및 연준·한국은행 공식 발표 이력 |
| `site/data/*.json` | 배포 시 생성하는 시계열·이벤트·해설 JSON |
| `private/market.json` | 로컬 전용 4개 지수 시계열. 기존 종가 보존, 누락된 값만 추가 |
| `private/trend-decoder-full.html` | 최근 1년의 로컬 ECharts 파일. 오프라인 열기 지원 |

공개 페이지는 출처를 붙인 기사형 일별 종가 해설과 미 재무부 금리 시계열을 제공합니다. 네 주가지수의 대량 시계열을 담는 로컬 디렉터리는 Git과 Pages 배포에서 제외합니다. 로컬 차트는 한국 거래일의 당일 국내 종가와 이전 미국 거래일 종가를 맞추고, 한국 휴장일에는 새 가격 행을 만들지 않습니다.

## 조사 결과 기록

로컬 작업은 확인한 데이터를 임시 JSON에 저장하고 아래 스크립트로 검증합니다. 입력에는 `date`, `us_session`, `kr_session`, `title`, `interpretation`, `follow_up`, `closes`(키는 `sp`, `nasdaq`, `kospi`, `kosdaq`), `sources` 목록이 필요합니다. 각 출처는 `market`(US 또는 KR), `label`, `url`을 포함합니다. 기존 해설과 종가는 자동으로 덮어쓰지 않습니다.

```sh
python scripts/record_report.py private/research-YYYY-MM-DD.json
python scripts/refresh.py
python scripts/refresh.py --validate
python -m http.server 8000 --bind 127.0.0.1 --directory site
```

한국 휴장일이나 주말 보고서는 실제로 확인한 최근 완료 거래일을 표시합니다. 중요한 정정이 필요한 경우 원문과 변경 사유를 확인한 뒤 별도 커밋으로 반영합니다.

공식 데이터는 [미 재무부 수익률 CSV](https://home.treasury.gov/interest-rates-data-csv-archive/), [미 연준 RSS](https://www.federalreserve.gov/feeds/feeds.htm), [한국은행 RSS](https://www.bok.or.kr/static/view/popup/rss_popup.html)를 참조합니다. Pages는 [GitHub Actions 배포](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)를 사용합니다.
