"""냉장고 지킴이 (FridgeKeeper) - Streamlit 웹앱."""
from datetime import timedelta

import altair as alt
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

import ai  # noqa: E402
import db  # noqa: E402
import storage  # noqa: E402

st.set_page_config(page_title="냉장고 지킴이", page_icon="❄️", layout="wide")


@st.cache_resource
def get_engine():
    engine = db.get_engine()
    db.init_db(engine)
    return engine


try:
    engine = get_engine()
except Exception as e:  # DB 연결 실패 시 원인을 화면에 보여준다
    st.error(f"데이터베이스에 연결하지 못했어요. 잠시 후 새로고침해 주세요.\n\n{type(e).__name__}")
    st.stop()

today = db.today_kst()


def dday_label(expiry):
    d = (expiry - today).days
    if d < 0:
        return f"D+{-d} (지남)", "🔴"
    if d == 0:
        return "D-Day", "🔴"
    if d <= 3:
        return f"D-{d}", "🟠"
    return f"D-{d}", "🟢"


# ---------------- 사이드바 ----------------
with st.sidebar:
    st.title("❄️ 냉장고 지킴이")
    st.caption("AI 기반 식재료 유통기한 관리 및 레시피 추천")
    unread = db.list_notifications(engine, unread_only=True)
    st.metric("읽지 않은 알림", f"{len(unread)}개")
    st.divider()
    st.markdown("**연결 상태**")
    st.write("🗄️ DB:", "Azure SQL Database" if engine.dialect.name == "mssql" else "로컬 SQLite")
    st.write("🖼️ 사진:", "Azure Blob Storage" if storage.is_cloud() else "로컬 폴더")
    st.write("🤖 AI:", "Azure OpenAI" if ai.is_configured() else "규칙 기반(미설정)")
    st.caption(f"오늘 (KST): {today:%Y-%m-%d}")

tab_list, tab_add, tab_alert, tab_recipe, tab_stats = st.tabs(
    ["🧊 내 냉장고", "➕ 재료 등록", f"🔔 알림 ({len(unread)})", "🍳 AI 레시피", "📊 통계"])

# ---------------- 내 냉장고 (목록·검색·소비/폐기) ----------------
with tab_list:
    st.subheader("보관 중인 재료")
    c1, c2 = st.columns([1, 2])
    category = c1.selectbox("분류", ["전체"] + db.CATEGORIES)
    keyword = c2.text_input("이름 검색", placeholder="예: 우유")
    items = db.list_ingredients(engine, "stored", category, keyword.strip() or None)

    if not items:
        st.info("보관 중인 재료가 없어요. '재료 등록' 탭에서 추가해 보세요.")
    soon = [i for i in items if (i["expiry_date"] - today).days <= 3]
    if soon:
        st.warning(f"유통기한이 3일 이내인 재료가 {len(soon)}개 있어요: " + ", ".join(i["name"] for i in soon))

    cols = st.columns(3)
    for idx, it in enumerate(items):
        label, dot = dday_label(it["expiry_date"])
        with cols[idx % 3].container(border=True):
            img = storage.photo_for_display(it["image_url"])
            if img:
                st.image(img, width="stretch")
            st.markdown(f"**{it['name']}** · {it['category']}")
            st.markdown(f"{dot} **{label}** · {it['expiry_date']:%Y-%m-%d} · 수량 {it['quantity']}")
            b1, b2 = st.columns(2)
            if b1.button("✅ 다 먹음", key=f"c{it['id']}", width="stretch"):
                db.set_status(engine, it["id"], "consumed")
                st.toast(f"{it['name']} 소비 처리했어요")
                st.rerun()
            if b2.button("🗑️ 폐기", key=f"d{it['id']}", width="stretch"):
                db.set_status(engine, it["id"], "discarded")
                st.toast(f"{it['name']} 폐기 처리했어요")
                st.rerun()

# ---------------- 재료 등록 ----------------
with tab_add:
    st.subheader("새 재료 등록")
    with st.form("add_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        name = c1.text_input("재료 이름 *", placeholder="예: 우유")
        category = c2.selectbox("분류 *", db.CATEGORIES)
        c3, c4 = st.columns(2)
        quantity = c3.text_input("수량", value="1", placeholder="예: 1팩, 300g")
        expiry = c4.date_input("유통기한 *", value=today + timedelta(days=7))
        photo = st.file_uploader("사진 (선택)", type=["jpg", "jpeg", "png", "webp"])
        submitted = st.form_submit_button("등록하기", type="primary")
    if submitted:
        if not name.strip():
            st.error("재료 이름을 입력해 주세요.")
        else:
            image_url = None
            if photo is not None:
                with st.spinner("사진 업로드 중..."):
                    image_url = storage.upload_photo(photo.getvalue(), photo.name, photo.type)
            db.add_ingredient(engine, name.strip(), category, quantity.strip() or "1", expiry, image_url)
            st.success(f"'{name.strip()}' 등록 완료!")

# ---------------- 알림 ----------------
with tab_alert:
    st.subheader("유통기한 알림")
    st.caption("Azure Functions 가 매일 오전 9시(KST)에 유통기한 3일 이내 재료를 점검해 알림을 만들어요.")
    c1, c2 = st.columns(2)
    if c1.button("지금 점검하기"):
        n = db.create_expiry_notifications(engine)
        st.toast(f"새 알림 {n}개 생성")
        st.rerun()
    if c2.button("모두 읽음 처리"):
        db.mark_all_read(engine)
        st.rerun()
    notes = db.list_notifications(engine)
    if not notes:
        st.info("알림이 없어요.")
    for n in notes[:50]:
        icon = "🔵" if not n["is_read"] else "⚪"
        st.markdown(f"{icon} `{n['notify_date']:%m/%d}` {n['message']}")

# ---------------- AI 레시피 ----------------
with tab_recipe:
    st.subheader("보유 재료로 레시피 추천받기")
    stored = db.list_ingredients(engine, "stored")
    if not stored:
        st.info("먼저 재료를 등록해 주세요.")
    else:
        urgent_default = [i["name"] for i in stored if (i["expiry_date"] - today).days <= 3]
        all_names = list(dict.fromkeys(i["name"] for i in stored))
        selected = st.multiselect("사용할 재료", all_names, default=urgent_default or all_names[:3])
        c1, c2 = st.columns([1, 3])
        servings = c1.number_input("인분", 1, 4, 1)
        extra = c2.text_input("추가 요청 (선택)", placeholder="예: 매운 거, 15분 안에")
        if st.button("🍳 레시피 추천받기", type="primary", disabled=not selected):
            urgent = [n for n in selected if n in urgent_default]
            with st.spinner("AI가 레시피를 고민하는 중..."):
                try:
                    text, engine_name = ai.recommend(selected, urgent, servings, extra)
                    db.save_recipe(engine, selected, text)
                    st.caption(f"생성: {engine_name}")
                    st.markdown(text)
                except Exception as e:
                    st.error(f"레시피 생성에 실패했어요: {type(e).__name__}")

    with st.expander("최근 추천 기록"):
        for r in db.list_recipes(engine):
            st.markdown(f"**{r['created_at']:%Y-%m-%d %H:%M}** · {r['ingredients']}")
            st.markdown(r["recipe_text"])
            st.divider()

# ---------------- 통계 ----------------
with tab_stats:
    st.subheader("통계 대시보드")
    rows = db.all_ingredients(engine)
    if not rows:
        st.info("데이터가 아직 없어요.")
    else:
        df = pd.DataFrame(rows)
        df["상태"] = df["status"].map(db.STATUS_LABEL)
        total_done = df[df.status.isin(["consumed", "discarded"])]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("보관 중", int((df.status == "stored").sum()))
        c2.metric("소비", int((df.status == "consumed").sum()))
        c3.metric("폐기", int((df.status == "discarded").sum()))
        rate = (total_done.status == "consumed").mean() * 100 if len(total_done) else 0
        c4.metric("소비율", f"{rate:.0f}%")

        left, right = st.columns(2)
        with left:
            st.markdown("**월별 소비 / 폐기**")
            if len(total_done):
                m = total_done.copy()
                m["월"] = pd.to_datetime(m["status_changed_at"]).dt.strftime("%Y-%m")
                monthly = m.groupby(["월", "상태"]).size().reset_index(name="개수")
                chart = alt.Chart(monthly).mark_bar().encode(
                    x=alt.X("월:N", title=None), y=alt.Y("개수:Q"),
                    color=alt.Color("상태:N", scale=alt.Scale(domain=["소비", "폐기"], range=["#2a9d8f", "#e76f51"])),
                    xOffset="상태:N")
                st.altair_chart(chart, width="stretch")
            else:
                st.caption("소비·폐기 기록이 생기면 표시돼요.")
        with right:
            st.markdown("**분류별 보관 현황**")
            s = df[df.status == "stored"].groupby("category").size().reset_index(name="개수")
            if len(s):
                pie = alt.Chart(s).mark_arc(innerRadius=50).encode(
                    theta="개수:Q", color=alt.Color("category:N", title="분류"))
                st.altair_chart(pie, width="stretch")
            else:
                st.caption("보관 중인 재료가 없어요.")
