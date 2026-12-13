"""데이터베이스 계층 (Azure SQL Database / 로컬 SQLite).

환경변수 DATABASE_URL 이 있으면 Azure SQL Database에 연결하고,
없으면 로컬 개발용 SQLite 파일(data/fridge.db)을 사용한다.
"""
import os
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Boolean, Column, Date, DateTime, Integer, MetaData, String, Table,
    UnicodeText, Unicode, create_engine, func, select, update, and_,
)

KST = ZoneInfo("Asia/Seoul")

metadata = MetaData()

ingredients = Table(
    "ingredients", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", Unicode(100), nullable=False),
    Column("category", Unicode(30), nullable=False),
    Column("quantity", Unicode(30), nullable=False, default="1"),
    Column("expiry_date", Date, nullable=False),
    Column("image_url", Unicode(500)),
    Column("status", String(20), nullable=False, default="stored"),  # stored / consumed / discarded
    Column("created_at", DateTime, nullable=False),
    Column("status_changed_at", DateTime),
)

notifications = Table(
    "notifications", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ingredient_id", Integer, nullable=False),
    Column("message", Unicode(300), nullable=False),
    Column("notify_date", Date, nullable=False),
    Column("is_read", Boolean, nullable=False, default=False),
)

recipe_history = Table(
    "recipe_history", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ingredients", Unicode(500), nullable=False),
    Column("recipe_text", UnicodeText, nullable=False),
    Column("created_at", DateTime, nullable=False),
)

CATEGORIES = ["채소", "과일", "육류", "해산물", "유제품", "계란", "가공식품", "소스·양념", "음료", "기타"]
STATUS_LABEL = {"stored": "보관 중", "consumed": "소비", "discarded": "폐기"}


def now_kst() -> datetime:
    return datetime.now(KST).replace(tzinfo=None)


def today_kst() -> date:
    return datetime.now(KST).date()


def get_engine():
    url = os.getenv("DATABASE_URL")
    if not url:
        os.makedirs("data", exist_ok=True)
        url = "sqlite:///data/fridge.db"
    kwargs = {"pool_pre_ping": True}
    if url.startswith("mssql"):
        # Azure SQL 서버리스(무료 제공)는 자동 일시중지 후 첫 연결이 느릴 수 있어 넉넉히 기다린다.
        kwargs["connect_args"] = {"login_timeout": 60, "timeout": 60}
    return create_engine(url, **kwargs)


def init_db(engine, retries: int = 3):
    """테이블이 없으면 생성한다. DB가 깨어나는 중이면 몇 번 재시도한다."""
    for attempt in range(retries):
        try:
            metadata.create_all(engine)
            return
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(10)


# ---------- 식재료 ----------

def add_ingredient(engine, name, category, quantity, expiry_date, image_url=None):
    with engine.begin() as conn:
        conn.execute(ingredients.insert().values(
            name=name, category=category, quantity=quantity, expiry_date=expiry_date,
            image_url=image_url, status="stored", created_at=now_kst(),
        ))


def list_ingredients(engine, status="stored", category=None, keyword=None):
    q = select(ingredients)
    if status:
        q = q.where(ingredients.c.status == status)
    if category and category != "전체":
        q = q.where(ingredients.c.category == category)
    if keyword:
        q = q.where(ingredients.c.name.like(f"%{keyword}%"))
    q = q.order_by(ingredients.c.expiry_date.asc(), ingredients.c.id.asc())
    with engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(q)]


def set_status(engine, ingredient_id, status):
    with engine.begin() as conn:
        conn.execute(update(ingredients)
                     .where(ingredients.c.id == ingredient_id)
                     .values(status=status, status_changed_at=now_kst()))


# ---------- 알림 ----------

def create_expiry_notifications(engine, days: int = 3) -> int:
    """D-days 이내(지난 것 포함) 보관 중 재료에 대해 오늘 알림을 만든다.
    Azure Functions 타이머와 앱의 '지금 점검' 버튼이 같은 로직을 쓴다."""
    today = today_kst()
    limit = today + timedelta(days=days)
    created = 0
    with engine.begin() as conn:
        rows = conn.execute(select(ingredients).where(and_(
            ingredients.c.status == "stored", ingredients.c.expiry_date <= limit))).fetchall()
        for r in rows:
            exists = conn.execute(select(func.count()).select_from(notifications).where(and_(
                notifications.c.ingredient_id == r.id, notifications.c.notify_date == today))).scalar()
            if exists:
                continue
            d = (r.expiry_date - today).days
            if d < 0:
                msg = f"'{r.name}' 유통기한이 {-d}일 지났어요. 확인 후 폐기해 주세요."
            elif d == 0:
                msg = f"'{r.name}' 유통기한이 오늘까지예요!"
            else:
                msg = f"'{r.name}' 유통기한이 {d}일 남았어요 (D-{d})."
            conn.execute(notifications.insert().values(
                ingredient_id=r.id, message=msg, notify_date=today, is_read=False))
            created += 1
    return created


def list_notifications(engine, unread_only=False):
    q = select(notifications).order_by(notifications.c.notify_date.desc(), notifications.c.id.desc())
    if unread_only:
        q = q.where(notifications.c.is_read == False)  # noqa: E712
    with engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(q)]


def mark_all_read(engine):
    with engine.begin() as conn:
        conn.execute(update(notifications).values(is_read=True))


# ---------- 레시피 기록 ----------

def save_recipe(engine, ingredient_names, recipe_text):
    with engine.begin() as conn:
        conn.execute(recipe_history.insert().values(
            ingredients=", ".join(ingredient_names)[:500], recipe_text=recipe_text, created_at=now_kst()))


def list_recipes(engine, limit=10):
    q = select(recipe_history).order_by(recipe_history.c.created_at.desc()).limit(limit)
    with engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(q)]


# ---------- 통계 ----------

def all_ingredients(engine):
    with engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(select(ingredients))]
