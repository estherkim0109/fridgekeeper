"""Azure Functions - 매일 유통기한 점검 후 알림 생성.

- expiry_check: Timer Trigger, 매일 00:00 UTC (= 09:00 KST)
- expiry_check_now: HTTP Trigger, 시연·테스트용 수동 실행 (함수 키 필요)
웹앱과 같은 Azure SQL Database 의 ingredients 테이블을 읽어 notifications 테이블에 기록한다.
"""
import json
import logging
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import azure.functions as func
from sqlalchemy import create_engine, text

app = func.FunctionApp()
KST = ZoneInfo("Asia/Seoul")
DAYS = int(os.getenv("NOTIFY_DAYS", "3"))


def run_check() -> int:
    engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True,
                           connect_args={"login_timeout": 60, "timeout": 60})
    today = datetime.now(KST).date()
    limit = today + timedelta(days=DAYS)
    created = 0
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT id, name, expiry_date FROM ingredients "
            "WHERE status = 'stored' AND expiry_date <= :limit"), {"limit": limit}).fetchall()
        for r in rows:
            exists = conn.execute(text(
                "SELECT COUNT(*) FROM notifications WHERE ingredient_id = :iid AND notify_date = :d"),
                {"iid": r.id, "d": today}).scalar()
            if exists:
                continue
            expiry = r.expiry_date if not isinstance(r.expiry_date, str) else datetime.fromisoformat(r.expiry_date).date()
            d = (expiry - today).days
            if d < 0:
                msg = f"'{r.name}' 유통기한이 {-d}일 지났어요. 확인 후 폐기해 주세요."
            elif d == 0:
                msg = f"'{r.name}' 유통기한이 오늘까지예요!"
            else:
                msg = f"'{r.name}' 유통기한이 {d}일 남았어요 (D-{d})."
            conn.execute(text(
                "INSERT INTO notifications (ingredient_id, message, notify_date, is_read) "
                "VALUES (:iid, :msg, :d, 0)"), {"iid": r.id, "msg": msg, "d": today})
            created += 1
    engine.dispose()
    return created


@app.timer_trigger(schedule="0 0 0 * * *", arg_name="timer", run_on_startup=False, use_monitor=True)
def expiry_check(timer: func.TimerRequest) -> None:
    n = run_check()
    logging.info("유통기한 점검 완료: 새 알림 %d개", n)


@app.route(route="check", auth_level=func.AuthLevel.FUNCTION)
def expiry_check_now(req: func.HttpRequest) -> func.HttpResponse:
    n = run_check()
    return func.HttpResponse(json.dumps({"created": n}, ensure_ascii=False),
                             mimetype="application/json")
