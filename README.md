# Trend Decoder

ECharts로 한국·미국 주가지수와 미 국채 10년물 수익률을 같은 날짜축에 보여 주는 정적 대시보드입니다. 주가지수 겹쳐 보기에서도 각 선의 세로축에 실제 지수가 표시됩니다.

## 데이터와 갱신

| 파일 | 내용 |
|---|---|
| `site/data/market.json` | 최근 1년 서울 거래일 스냅샷, 미국 주식·국채 현지 거래일, 원본 값과 출처 |
| `site/data/events.json` | 차트 시간축에 표시할 편집 이벤트 및 연준·한국은행 공식 발표 |
| `site/data/notes.json` | 일별 사실·해석·다음 확인 항목과 출처 |
| `content/events.json`, `content/notes.json` | 저장소에서 관리하는 이벤트 원본과 편집 해설 |

GitHub Actions가 매일 **19:17 KST**에 실행되도록 예약합니다. 기본 브랜치의 사이트 변경과 **Run workflow**로도 실행할 수 있습니다. 시세와 금리를 갱신하고 공식 RSS에서 발표를 추가한 다음, 직전 서울 스냅샷과의 변화를 수치 기반 해설로 생성합니다. 같은 날 편집 해설이 있으면 우선합니다. 공휴일이나 주말에는 최근 거래일 시세를 유지합니다. 갱신이나 검증이 실패하면 마지막 배포가 유지됩니다.

미국 관측일은 서울 거래일보다 앞서도록 맞춥니다. 공개 시세·해설 JSON은 Pages 배포물에서 서빙하고, 공식 이벤트 이력과 편집 원본을 Git에서 관리합니다.

## GitHub Pages 연결

1. 저장소 **Settings → Pages → Build and deployment → Source**에서 **GitHub Actions**를 선택합니다.
2. **Settings → Secrets and variables → Actions**에 `EODHD_API_TOKEN`을 Repository secret으로 추가합니다. EODHD에서 지수 4종의 과거 종가와 공개 표시 권한이 있는 키를 사용합니다.
3. 지수 목록에서 티커가 하나로 정해지지 않으면 **Variables**에 `EODHD_SP`, `EODHD_NASDAQ`, `EODHD_KOSPI`, `EODHD_KOSDAQ` 중 필요한 값을 공급자가 확인해 준 전체 심볼로 등록합니다. 예를 들어 S&P 500은 `GSPC.INDX`입니다.
4. **Actions → Trend Decoder · Daily Pages → Run workflow**에서 첫 배포를 실행합니다. **deploy** 작업에 표시된 URL에서 실제 페이지와 세 JSON을 확인합니다.

공급자와 업무 흐름은 [EODHD 일별 종가 API](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes), [EODHD 공개 사용 조건](https://eodhd.com/help/commercial), [GitHub Pages 워크플로](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages), [미 연준 RSS](https://www.federalreserve.gov/feeds/feeds.htm), [한국은행 RSS](https://www.bok.or.kr/static/view/popup/rss_popup.html)를 참고하세요.

## 로컬 미리보기

기존 HTML에서 옮긴 로컬 표본이 있는 작업 폴더에서 아래처럼 실행합니다. 처음 클론한 폴더에서 표본을 새로 받으려면 환경변수 `EODHD_API_TOKEN`을 설정한 뒤 먼저 `python scripts/refresh.py`를 실행합니다.

```sh
python scripts/refresh.py --validate
python -m http.server 8000 --bind 127.0.0.1 --directory site
```

브라우저에서 [로컬 미리보기](http://127.0.0.1:8000/)를 엽니다. ECharts와 스타일은 사이트 파일에 포함됩니다.
