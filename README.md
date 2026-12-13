# ❄️ 냉장고 지킴이 (FridgeKeeper)

AI 기반 식재료 유통기한 관리 및 레시피 추천 웹 서비스
충남대학교 컴퓨터융합학부 · 클라우드응용SW개발 개인 프로젝트

식재료를 사진과 함께 등록하면 클라우드에 저장되고, 유통기한이 임박한 재료를 매일 자동으로 알려주며,
보유 재료로 만들 수 있는 요리를 AI가 추천해 주는 Streamlit 웹앱입니다.

## 주요 기능

| 기능 | 설명 | 사용 기술 |
|---|---|---|
| 식재료 등록 | 이름·분류·수량·유통기한 입력, 사진 업로드 | Azure SQL Database, Azure Blob Storage |
| 목록 조회·검색 | 보관 중 재료를 D-day 순 정렬, 분류 필터·이름 검색 | Azure SQL Database |
| 유통기한 알림 | 매일 09:00(KST) 유통기한 3일 이내 재료를 점검해 알림 생성 | Azure Functions (Timer Trigger) |
| AI 레시피 추천 | 선택 재료·임박 재료로 만들 수 있는 요리 2가지 추천, 기록 저장 | Azure OpenAI |
| 소비·폐기 처리 | 다 먹은 재료는 소비, 버린 재료는 폐기로 상태 변경 | Azure SQL Database |
| 통계 대시보드 | 월별 소비/폐기, 분류별 보관 현황 차트 | Streamlit, Altair |

## 아키텍처

![아키텍처](docs/architecture.png)

- **Azure Web App for Containers**: Docker 이미지로 Streamlit 앱 실행 (포트 8000)
- **Azure Container Registry**: 앱 Docker 이미지 저장소
- **Azure SQL Database**: `ingredients`, `notifications`, `recipe_history` 테이블
- **Azure Blob Storage**: 식재료 사진 (비공개 컨테이너, 화면 표시 시 1시간 읽기 전용 SAS URL 발급)
- **Azure Functions (Flex Consumption, Python)**: 매일 유통기한 점검 → `notifications` 기록
- **Azure OpenAI**: 보유 재료 기반 레시피 생성

## 폴더 구조

```
fridgekeeper/
├── app/                    # Streamlit 웹앱 (Docker 이미지로 배포)
│   ├── app.py              # 화면 (탭: 내 냉장고, 재료 등록, 알림, AI 레시피, 통계)
│   ├── db.py               # SQLAlchemy 테이블 정의·쿼리 (Azure SQL / 로컬 SQLite)
│   ├── storage.py          # Blob Storage 업로드·SAS URL (로컬 폴더 대체)
│   ├── ai.py               # Azure OpenAI 레시피 추천 (미설정 시 규칙 기반)
│   └── requirements.txt
├── functions/              # Azure Functions (유통기한 점검)
│   ├── function_app.py     # Timer Trigger + 수동 실행용 HTTP Trigger
│   ├── host.json
│   ├── requirements.txt
│   └── local.settings.json.example
├── docs/                   # 아키텍처 구성도, 결과보고서
├── deploy.sh               # Azure 배포 명령어 모음
├── Dockerfile
├── .env.example            # 환경변수 예시 (실제 키는 .env 에만, Git 제외)
└── README.md
```

## 실행 환경

- Python 3.12 (Docker 이미지 `python:3.12-slim`)
- 주요 라이브러리: Streamlit, pandas, Altair, SQLAlchemy, pymssql, azure-storage-blob, openai, azure-functions
- Docker Desktop, Azure CLI, Azure Functions Core Tools v4

## 로컬 실행

환경변수를 비워 두면 **로컬 SQLite + 로컬 폴더 + 규칙 기반 추천**으로 동작하므로 Azure 없이도 실행할 수 있습니다.

```bash
# 1) Python 가상환경
cd app
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

```bash
# 2) Docker
docker build -t fridgekeeper .
docker run -p 8000:8000 --env-file .env fridgekeeper   # http://localhost:8000
```

Azure 리소스에 연결하려면 `.env.example` 을 `.env` 로 복사하고 값을 채웁니다. `.env` 는 `.gitignore` 에 포함되어 GitHub 에 올라가지 않습니다.

| 환경변수 | 설명 |
|---|---|
| `DATABASE_URL` | `mssql+pymssql://<user>:<pw>@<server>.database.windows.net/<db>` |
| `AZURE_STORAGE_CONNECTION_STRING` | Blob Storage 연결 문자열 |
| `AZURE_STORAGE_CONTAINER` | 사진 컨테이너 이름 (기본 `ingredient-photos`) |
| `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_API_KEY` / `AZURE_OPENAI_DEPLOYMENT` | Azure OpenAI 연결 정보 |

## Azure 배포

> 배포 주소 https://fridgekeeper-gdudp.azurewebsites.net 에서 실행을 확인하고 화면을 캡처(`docs/screenshots/`)한 뒤, 비용 정리를 위해 2026-12-13에 리소스 그룹을 삭제했습니다. 아래 `deploy.sh` 로 같은 구성을 다시 만들 수 있습니다(주소는 새로 생성됨).

`deploy.sh` 에 실제 사용한 명령어를 순서대로 정리했습니다. 요약:

1. 리소스 그룹 생성 (`rg-fridgekeeper`, Korea Central)
2. Azure SQL Database (무료 제공 서버리스) + 방화벽 규칙
3. Storage Account (Standard_LRS) + `ingredient-photos` 컨테이너
4. Azure OpenAI 리소스 + 모델 배포
5. Container Registry (Basic) 생성 → `docker build --platform linux/amd64` → `docker push`
6. App Service Plan (Linux B1) + Web App for Containers, 앱 설정에 환경변수 등록 (`WEBSITES_PORT=8000`)
7. Function App (Flex Consumption, Python 3.12) 생성 → `func azure functionapp publish`

## 보안

- 키·비밀번호는 코드에 넣지 않고 환경변수(로컬 `.env`, Azure 앱 설정)로만 주입
- `.gitignore`, `.dockerignore` 로 `.env`, `local.settings.json`, 로컬 데이터 제외
- Blob 컨테이너는 익명 접근을 막고, 시간 제한 SAS URL 로만 사진 표시
- Functions 수동 실행 HTTP 엔드포인트는 함수 키 필요 (`auth_level=FUNCTION`)
