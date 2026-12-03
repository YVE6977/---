import hashlib
import os
import zipfile
from datetime import date, datetime
from io import BytesIO
import urllib.parse
import urllib.request
import json

import pandas as pd
import streamlit as st


# ==========================================================
# 1. 基本設定與資料字典
# ==========================================================
st.set_page_config(
    page_title="ESG 產業數據管理平台",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="collapsed",
)

INDUSTRIES = ["旅館業", "便利商店", "餐飲服務業"]
INDUSTRY_IMAGES = {
    "旅館業": "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=1200&q=80",
    "便利商店": "https://www.7-11.com.tw/upload3/csr/news/20180718155331_2.jpg",
    "餐飲服務業": "https://www.bu.edu/bhr/files/2025/03/2023-12-06_SHLV_Opening-Week_0053-1-636x425.jpg",
}
EQUIPMENT = ["熱水器", "冷氣", "冰箱", "中央空調", "冰水主機", "天然氣鍋爐"]
REFRIGERANT_EQUIPMENT = ["冷氣", "冰箱", "中央空調", "冰水主機"]
REFRIGERANTS = [
    "R-22", "R-32", "R-410A", "R-134a", "R-404A", "R-407C",
    "R-290", "R-600a", "R-123", "R-1234yf", "R-1234ze", "其他",
]
REFRIGERANT_GWP = {
    "R-22": 1960, "R-32": 771, "R-410A": 2256, "R-134A": 1530,
    "R-404A": 4728, "R-407C": 1908, "R-123": 90,
    "R-1234YF": 0.501, "R-1234ZE": 1.37,
}
EXTINGUISHERS = [
    "BC 乾粉滅火器", "KBC 乾粉滅火器", "二氧化碳滅火器", "潔淨滅火器"
]
FUELS = ["92 無鉛汽油", "95 無鉛汽油", "98 無鉛汽油", "柴油"]
GWP_CH4, GWP_N2O, KCAL_TO_TJ = 28, 265, 4.1868e-9

FUEL_PARAMETERS = {
    "LPG_kg": (63100, 1, 0.1, 10972, "公斤（kg）", "液化石油氣",
               "環境部114年度液化石油氣低位熱值及固定燃燒排放係數"),
    "NG1_m3": (56100, 5, 0.1, 8067, "立方公尺（m³）", "天然氣 NG1",
               "環境部114年度NG1天然氣低位熱值及固定燃燒排放係數"),
    "NG2_m3": (56100, 5, 0.1, 8728, "立方公尺（m³）", "天然氣 NG2",
               "環境部114年度NG2天然氣低位熱值及固定燃燒排放係數"),
    "gas92": (69300, 33, 3.2, 7586, "公升（L）", "92 無鉛汽油",
              "環境部114年度車用汽油低位熱值及公路運輸排放係數表"),
    "gas95": (69300, 33, 3.2, 7586, "公升（L）", "95 無鉛汽油",
              "環境部114年度車用汽油低位熱值及公路運輸排放係數表"),
    "gas98": (69300, 33, 3.2, 7586, "公升（L）", "98 無鉛汽油",
              "環境部114年度車用汽油低位熱值及公路運輸排放係數表"),
    "diesel_stationary": (74100, 3, 0.6, 8636, "公升（L）", "柴油（固定燃燒）",
                          "環境部114年度柴油低位熱值及固定燃燒排放係數表"),
    "diesel_mobile": (74100, 3.9, 3.9, 8636, "公升（L）", "柴油（公路運輸）",
                      "環境部114年度柴油低位熱值及公路運輸排放係數表"),
}
ELECTRICITY_FACTORS = {
    2024: (0.474, "經濟部能源署2024年電力排碳係數0.474 kgCO₂e/kWh"),
    2025: (0.466, "經濟部能源署2025年電力排碳係數0.466 kgCO₂e/kWh"),
}
# 台電官方公告近五年全系統線路損失率（來源：https://www.taipower.com.tw/2289/2363/48864/51157/normalPost）
TAIPOWER_LINE_LOSS_RATES = {
    2021: (3.82, "台電公告2021年全系統線路損失率 3.82%"),
    2022: (3.53, "台電公告2022年全系統線路損失率 3.53%"),
    2023: (3.20, "台電公告2023年全系統線路損失率 3.20%"),
    2024: (2.93, "台電公告2024年全系統線路損失率 2.93%"),
    2025: (3.19, "台電公告2025年全系統線路損失率 3.19%"),
}

# 化糞池生活污水／污泥處理排放係數（環境部溫室氣體排放係數管理表：0.00000159375 公噸 CH4 / 人-小時 * IPCC AR5 GWP100 28 = 0.044625 kgCO2e / 人-小時）
SEPTIC_CO2E_PER_PERSON_HOUR = round(0.00000159375 * 1000 * GWP_CH4, 6)

# 營運廢棄物處理排放係數（環境部溫室氣體排放係數管理表 & 環境部產品碳足跡資訊網 CFP）
WASTE_TREATMENT_FACTORS = {
    "化糞池（生活污水／污泥處理）": {
        "default_unit": "人-小時",
        "units": {
            "人-小時": SEPTIC_CO2E_PER_PERSON_HOUR,
            "人-日": round(SEPTIC_CO2E_PER_PERSON_HOUR * 24, 6),
            "人-年": round(SEPTIC_CO2E_PER_PERSON_HOUR * 2400, 6),
        },
        "source": "環境部《溫室氣體排放係數管理表》（化糞池 CH4 係數 0.00000159375 公噸/人-小時 × IPCC AR5 GWP100 28）",
    },
    "一般事業廢棄物（焚化處理）": {
        "default_unit": "公斤（kg）",
        "units": {
            "公斤（kg）": 0.3600,
            "公噸（t）": 360.0000,
        },
        "source": "環境部《產品碳足跡資訊網》（CFP 一般廢棄物焚化處理參考係數 0.3600 kgCO₂e/kg）",
    },
    "一般事業廢棄物（掩埋處理）": {
        "default_unit": "公斤（kg）",
        "units": {
            "公斤（kg）": 0.396245,
            "公噸（t）": 396.2450,
        },
        "source": "環境部《產品碳足跡資訊網》（CFP 廢棄物掩埋處理參考係數 0.3962 kgCO₂e/kg）",
    },
    "廚餘／有機廢棄物處理": {
        "default_unit": "公斤（kg）",
        "units": {
            "公斤（kg）": 0.3600,
            "公噸（t）": 360.0000,
        },
        "source": "環境部《產品碳足跡資訊網》（CFP 有機／廚餘廢棄物處理參考係數 0.3600 kgCO₂e/kg）",
    },
    "資源回收物清運處理": {
        "default_unit": "公斤（kg）",
        "units": {
            "公斤（kg）": 0.3467,
            "公噸（t）": 346.7000,
        },
        "source": "環境部《產品碳足跡資訊網》（CFP 資源回收物處理參考係數 0.3467 kgCO₂e/kg）",
    },
}


def fuel_factor(fuel_key):
    """依燃料鍵值計算單位燃料排放係數（kgCO₂e / 單位）。"""
    if fuel_key not in FUEL_PARAMETERS:
        return 0.0
    ef_co2, ef_ch4, ef_n2o, net_calorific, _, _, _ = FUEL_PARAMETERS[fuel_key]
    tj_per_unit = net_calorific * KCAL_TO_TJ
    return float(
        ef_co2 * tj_per_unit
        + ef_ch4 * 1e-6 * GWP_CH4 * tj_per_unit
        + ef_n2o * 1e-6 * GWP_N2O * tj_per_unit
    )


# 碳排放源 API 預設端點與官方開放資料連結（環境部環境資料開放平臺 CFP_P_02 碳足跡排放係數）
DEFAULT_EMISSION_API_URL = "https://data.moenv.gov.tw/api/v2/cfp_p_02"
EMISSION_API_PORTAL_URL = "https://data.moenv.gov.tw/dataset/detail/CFP_P_02"
EMISSION_API_GUIDE_URL = "https://data.moenv.gov.tw/paradigm"


def load_transport_factors_from_excel(file_path="data/資料庫.xlsx", sheet_name="運輸排放係數"):
    """從指定的 Excel 檔案與工作表讀取運輸排放係數資料。"""
    resolved_path = file_path
    if not os.path.isabs(resolved_path) and not os.path.exists(resolved_path):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        candidate = os.path.join(base_dir, resolved_path)
        if os.path.exists(candidate):
            resolved_path = candidate

    if not os.path.exists(resolved_path):
        return {}, f"找不到檔案 {resolved_path}"

    try:
        df = pd.read_excel(resolved_path, sheet_name=sheet_name)
        if df is None or df.empty:
            return {}, f"工作表「{sheet_name}」無資料"

        df.columns = [str(c).strip() for c in df.columns]
        if "碳排放係數名稱" not in df.columns:
            return {}, f"工作表「{sheet_name}」找不到「碳排放係數名稱」欄位"

        factor_col = next(
            (c for c in ["排放係數", "碳排放係數", "係數", "排放係數（kgCO2e/單位）", "排放係數(kgCO2e/單位)"] if c in df.columns),
            None
        )
        unit_col = next(
            (c for c in ["單位", "活動量單位", "係數單位"] if c in df.columns),
            None
        )
        source_col = next(
            (c for c in ["係數來源", "資料來源", "來源", "備註"] if c in df.columns),
            None
        )

        records = {}
        for _, row in df.iterrows():
            name = str(row.get("碳排放係數名稱", "")).strip()
            if not name:
                continue
            ef_val = 0.0
            if factor_col is not None:
                try:
                    ef_val = float(row.get(factor_col))
                except (TypeError, ValueError):
                    ef_val = 0.0
            unit_val = str(row.get(unit_col, "")).strip() if unit_col else "延噸公里（t-km）"
            if not unit_val:
                unit_val = "延噸公里（t-km）"
            source_val = str(row.get(source_col, "")).strip() if source_col else f"{file_path}（{sheet_name}）"
            if not source_val:
                source_val = f"{file_path}（{sheet_name}）"
            records[name] = {
                "factor": ef_val,
                "unit": unit_val,
                "source": source_val,
            }
        return records, ""
    except Exception as exc:
        return {}, f"讀取 {resolved_path} 失敗：{exc}"


def query_emission_source_api(keyword="", api_url=DEFAULT_EMISSION_API_URL, api_key="", limit=50):
    """查詢碳排放源 API（支援環境部開放資料 API 格式與本機／自訂 JSON 端點），並提供備援係數資料。"""
    fallback_sources = [
        {"係數名稱": "92 無鉛汽油（固定／移動燃燒參考）", "碳排放係數": round(fuel_factor("gas92"), 6), "單位": "公升（L）", "資料來源": FUEL_PARAMETERS["gas92"][6]},
        {"係數名稱": "95 無鉛汽油（固定／移動燃燒參考）", "碳排放係數": round(fuel_factor("gas95"), 6), "單位": "公升（L）", "資料來源": FUEL_PARAMETERS["gas95"][6]},
        {"係數名稱": "98 無鉛汽油（固定／移動燃燒參考）", "碳排放係數": round(fuel_factor("gas98"), 6), "單位": "公升（L）", "資料來源": FUEL_PARAMETERS["gas98"][6]},
        {"係數名稱": "柴油（固定燃燒）", "碳排放係數": round(fuel_factor("diesel_stationary"), 6), "單位": "公升（L）", "資料來源": FUEL_PARAMETERS["diesel_stationary"][6]},
        {"係數名稱": "液化石油氣 LPG", "碳排放係數": round(fuel_factor("LPG_kg"), 6), "單位": "公斤（kg）", "資料來源": FUEL_PARAMETERS["LPG_kg"][6]},
        {"係數名稱": "天然氣 NG1", "碳排放係數": round(fuel_factor("NG1_m3"), 6), "單位": "立方公尺（m³）", "資料來源": FUEL_PARAMETERS["NG1_m3"][6]},
        {"係數名稱": "電力排碳係數（2025年）", "碳排放係數": 0.466, "單位": "度（kWh）", "資料來源": ELECTRICITY_FACTORS[2025][1]},
        {"係數名稱": "化糞池生活污水／污泥處理", "碳排放係數": SEPTIC_CO2E_PER_PERSON_HOUR, "單位": "人-小時", "資料來源": WASTE_TREATMENT_FACTORS["化糞池（生活污水／污泥處理）"]["source"]},
        {"係數名稱": "一般事業廢棄物（焚化處理）", "碳排放係數": 0.3600, "單位": "公斤（kg）", "資料來源": WASTE_TREATMENT_FACTORS["一般事業廢棄物（焚化處理）"]["source"]},
        {"係數名稱": "自用大客車(柴油)", "碳排放係數": 0.0606, "單位": "延噸公里／人公里", "資料來源": "碳排放源 API／運輸排放係數參考"},
    ]

    # 若本機有 data/資料庫.xlsx，也一併納入檢索清單
    local_db, _ = load_transport_factors_from_excel("data/資料庫.xlsx", "運輸排放係數")
    for t_name, t_info in local_db.items():
        fallback_sources.append({
            "係數名稱": t_name,
            "碳排放係數": t_info.get("factor", 0.0),
            "單位": t_info.get("unit", "單位"),
            "資料來源": t_info.get("source", "data/資料庫.xlsx"),
        })

    api_rows = []
    api_message = ""
    clean_url = (api_url or "").strip()
    if clean_url:
        try:
            params = {"limit": int(limit), "offset": 0, "format": "json"}
            if api_key and api_key.strip():
                params["api_key"] = api_key.strip()
            sep = "&" if "?" in clean_url else "?"
            full_url = f"{clean_url}{sep}{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(full_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw_data = json.loads(resp.read().decode("utf-8", errors="replace"))
            records_raw = (
                raw_data.get("records", [])
                if isinstance(raw_data, dict)
                else (raw_data if isinstance(raw_data, list) else [])
            )
            for item_obj in records_raw:
                if not isinstance(item_obj, dict):
                    continue
                ef_name = str(
                    item_obj.get("name")
                    or item_obj.get("係數名稱")
                    or item_obj.get("productname")
                    or ""
                ).strip()
                ef_val_raw = (
                    item_obj.get("carbonfootprint")
                    or item_obj.get("係數")
                    or item_obj.get("value")
                    or 0.0
                )
                try:
                    ef_val = float(ef_val_raw)
                except (TypeError, ValueError):
                    ef_val = 0.0
                ef_unit = str(item_obj.get("unit") or item_obj.get("單位") or "單位").strip()
                if ef_name:
                    api_rows.append({
                        "係數名稱": ef_name,
                        "碳排放係數": ef_val,
                        "單位": ef_unit,
                        "資料來源": f"碳排放源 API（{clean_url}）",
                    })
            if api_rows:
                api_message = f"已從碳排放源 API 取得 {len(api_rows)} 筆資料（已合併內建與本機係數）。"
            else:
                api_message = "碳排放源 API 已連線但未回傳可解析係數，已改用內建／本機碳排放源資料。"
        except Exception as exc:
            api_message = f"碳排放源 API 暫時無法連線（{exc}），已自動改用內建／本機碳排放源資料。"
    else:
        api_message = "未填寫碳排放源 API 網址，已使用內建／本機碳排放源資料。"

    try:
        combined = api_rows + fallback_sources
        kw = (keyword or "").strip().lower()
        if kw:
            combined = [
                r for r in combined
                if kw in str(r.get("係數名稱", "")).lower()
                or kw in str(r.get("資料來源", "")).lower()
                or kw in str(r.get("單位", "")).lower()
            ]
        return pd.DataFrame(combined), api_message
    except Exception as exc:
        return pd.DataFrame(fallback_sources), f"碳排放源 API 查詢發生例外（{exc}），已改用備援碳排放源資料。"


# ==========================================================
# AI 客服小幫手（OpenAI Responses API + 知識庫 File Search）
# 金鑰讀取順序：Streamlit secrets → 環境變數 → 本機 碳排放源api/.env
# ==========================================================
def build_ai_context(src_df):
    """整理目前填報狀態，提供給 AI 參考（不會顯示給使用者）。"""
    records = st.session_state.get("records", [])
    company = st.session_state.get("company_info", {})
    lines = [
        f"- 產業類別：{st.session_state.get('industry') or '未指定'}",
        f"- 事業名稱：{company.get('事業名稱') or '尚未填寫'}",
        f"- 已登錄活動紀錄：{len(records)} 筆",
    ]
    for row in records[:20]:
        lines.append(f"  · {row.get('排放範疇', '')}｜{row.get('資料類別', '')}｜{row.get('項目名稱', '')}")
    if src_df is not None and not src_df.empty:
        lines.append("- 系統內建／碳排放源 API 參考係數（節錄）：")
        for r in src_df.head(10).to_dict("records"):
            lines.append(f"  · {r.get('係數名稱')}：{r.get('碳排放係數')} kgCO2e/{r.get('單位')}（{r.get('資料來源')}）")
    return "\n".join(lines)


def render_ai_display_result(display):
    labels = {
        "emission_source_name": "排放源", "judgment_status": "判斷狀態",
        "iso_category": "ISO 14064-1 類別", "ghg_scope": "GHG Protocol 範疇",
        "ghg_scope3_category": "範疇三類別", "activity_data": "建議活動數據",
        "pending_items": "待確認事項",
    }
    status_map = {"confirmed": "已確認", "pending_confirmation": "待確認", "insufficient_information": "資訊不足"}
    rows = []
    for key, label in labels.items():
        value = display.get(key)
        if value in (None, "", []):
            continue
        if key == "judgment_status":
            value = status_map.get(value, value)
        if isinstance(value, (list, dict)):
            value = json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else "、".join(map(str, value))
        rows.append({"欄位": label, "內容": str(value)})
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def render_ai_helper_chat(src_df):
    from esg_ai import AIChatError, ask_ai, load_ai_config

    config = load_ai_config()
    if config.ready:
        kb = "已連結知識庫" if config.vector_store_id else "未設定知識庫（OPENAI_VECTOR_STORE_ID）"
        st.caption(f"🤖 AI 模型：{config.model}｜{kb}")
    else:
        st.warning("尚未設定 OPENAI_API_KEY，AI 客服小幫手無法使用。"
                   "請在 Streamlit Cloud 的 App settings → Secrets（或本機 .streamlit/secrets.toml）中設定。")

    history = st.session_state.ai_chat_history
    for turn in history:
        with st.chat_message("user" if turn["role"] == "user" else "assistant"):
            st.markdown(turn["content"])
            if turn.get("display_result"):
                render_ai_display_result(turn["display_result"])
            if turn.get("sources"):
                with st.popover("📚 引用來源"):
                    for s in turn["sources"]:
                        st.markdown(f"**{s['filename']}**")
                        if s.get("text"):
                            st.caption(s["text"][:300] + ("…" if len(s["text"]) > 300 else ""))

    with st.form("ai_helper_form", clear_on_submit=True):
        user_q = st.text_area(
            "向 AI 客服小幫手提問（會結合知識庫、碳排放源資料與目前填報狀態）",
            placeholder="例如：便利商店範疇三的電力上游與輸配電損失怎麼算？",
            height=90,
        )
        c_send, c_clear = st.columns([1, 1])
        submitted = c_send.form_submit_button("送出問題", type="primary", disabled=not config.ready,
                                              use_container_width=True)
        cleared = c_clear.form_submit_button("清除對話", use_container_width=True)

    if cleared:
        st.session_state.ai_chat_history = []
        st.rerun()

    if submitted:
        q_text = (user_q or "").strip()
        if not q_text:
            st.warning("請先輸入想詢問的問題。")
            return
        messages = [{"role": t["role"], "content": t["content"]} for t in history[-20:]]
        messages.append({"role": "user", "content": q_text})
        with st.spinner("AI 客服小幫手思考中…"):
            try:
                result = ask_ai(messages, context=build_ai_context(src_df), config=config)
            except AIChatError as exc:
                st.error(str(exc))
                return
        history.append({"role": "user", "content": q_text})
        history.append({
            "role": "assistant",
            "content": result["reply"],
            "display_result": result.get("display_result"),
            "sources": result.get("sources", []),
        })
        st.rerun()


# 常見運輸碳排放係數名稱對應之排放係數（kgCO2e / 單位，例如自用大客車(柴油) = 6.060E-02 kgCO₂e）
DEFAULT_TRANSPORT_FACTOR_MAP = {
    "低地板甲類市區公車運輸服務(包含營業據點及公車站點排放)": 0.0450,
    "乙類市區公車運輸服務(包含營業據點及公車站點排放)": 0.0520,
    "普通甲類市區公車運輸服務(包含營業據點及公車站點排放)": 0.0480,
    "營業大客車(市區公車及公路客運-柴油)": 0.0580,
    "自用大客車(柴油)": 6.060e-02,
    "自用小客車(汽油)": 0.1850,
    "營業小客車(汽油)": 0.1920,
    "機器腳踏車(汽油)": 0.0550,
    "航空旅客運輸服務(松山-金門)": 0.1450,
    "臺灣鐵路運輸服務(柴聯車)": 0.0640,
    "臺灣鐵路運輸服務(電聯車)": 0.0320,
    "高速鐵路運輸服務": 0.0250,
    "營業大貨車(柴油)": 0.0890,
    "營業小貨車(柴油)": 0.1650,
    "營業小貨車(汽油)": 0.2100,
    "自用大貨車(柴油)": 0.0950,
    "自用小貨車(汽油)": 0.2050,
    "自用小貨車(柴油)": 0.1720,
}


def init_state():
    defaults = {
        "page": "home", "industry": "", "records": [],
        "vehicle_count": 2, "private_vehicle_count": 1,
        "uploaded_photos": {}, "entry_mode": "normal",
        "editor_version": 0,
        "ai_chat_history": [],
        "emission_api_url": DEFAULT_EMISSION_API_URL,
        "emission_api_key": "",
        "company_info": {
            "事業名稱": "", "統一編號": "", "負責人姓名": "",
            "聯絡人姓名": "", "聯絡人電話": "",
            "聯絡人電子信箱": "", "聯絡人傳真": "",
        },
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_state()


# ==========================================================
# 2. 共用工具
# ==========================================================
def as_float(value, default=0.0):
    try:
        if value in ("", None) or pd.isna(value):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_date(value):
    if value in ("", None):
        return None
    try:
        result = pd.to_datetime(value, errors="coerce")
        return None if pd.isna(result) else result.date()
    except Exception:
        return None


def safe_widget_value(key, value):
    """匯入資料時設定 widget 狀態；僅在 widget 建立前呼叫。"""
    st.session_state[key] = value


def get_scope(category, item):
    item, category = str(item), str(category)
    if category == "範疇三間接排放" or any(word in item for word in [
        "進貨紙杯", "包材與耗材", "電力上游", "輸配電損失", "新購入之設備",
        "員工通勤", "上游購買的資本物品", "銷售產品加工", "營運廢棄物處理", "運輸碳排放"
    ]):
        return "範疇三－其他間接排放"
    if "電費帳單" in item:
        return "範疇二－能源間接排放"
    if (
        category in ["公務車", "私有車", "公務車資料", "私有車資料",
                     "相關用品", "能源／燃料使用", "消防設備", "設備基本資料"]
        or any(word in item for word in ["冷媒", "滅火器", "潤滑劑", "汽油", "柴油", "瓦斯", "天然氣"])
    ):
        return "範疇一－直接排放"
    return "其他資料"


def normalize_record(record):
    row = dict(record)
    if not row.get("排放範疇"):
        row["排放範疇"] = get_scope(row.get("資料類別", ""), row.get("項目名稱", ""))
    return row


def calc_used_years(purchase_date):
    if not purchase_date:
        return ""
    today = date.today()
    years = today.year - purchase_date.year
    if (today.month, today.day) < (purchase_date.month, purchase_date.day):
        years -= 1
    return max(years, 0)


def add_record(category, item, **kwargs):
    company = st.session_state.company_info
    start = st.session_state.get("activity_start_date")
    end = st.session_state.get("activity_end_date")
    row = {
        "事業名稱": company["事業名稱"],
        "統一編號": company["統一編號"],
        "產業類別": st.session_state.industry,
        "資料類別": category,
        "項目名稱": item,
        "排放範疇": get_scope(category, item),
        "開始日期": start.strftime("%Y/%m/%d") if start else "",
        "結束日期": end.strftime("%Y/%m/%d") if end else "",
        "資料狀態": "新增資料",
    }
    row.update(kwargs)
    st.session_state.records.append(row)


def emission_value(row):
    value = row.get("冷媒估算排放量_kgCO2e", "")
    if value in ("", None):
        value = row.get("估算排放量_kgCO2e", "")
    return as_float(value)


def emission_dataframe(records):
    rows = []
    for source in records:
        row = normalize_record(source)
        amount = emission_value(row)
        if amount <= 0:
            continue

        category, item = row.get("資料類別", ""), row.get("項目名稱", "")
        if row.get("冷媒估算排放量_kgCO2e", "") not in ("", None):
            kind = "冷媒逸散"
            activity = row.get("盤查期間實際補充逸散量_kg", "")
            unit, factor = "kg", row.get("冷媒GWP100", "")
        elif category == "消防設備":
            kind = "消防設備逸散"
            activity = row.get("盤查期間實際噴放補充量_kg", "")
            unit, factor = "kg", row.get("GWP100", "")
        elif category == "相關用品":
            kind = "產品／自訂係數"
            activity = row.get("使用量", "")
            unit = row.get("單位", "")
            factor = row.get("產品排放係數_kgCO2e_每單位", "")
        elif category == "範疇三間接排放":
            kind = "範疇三間接排放"
            activity = row.get("使用量", "")
            unit = row.get("單位", "")
            factor = row.get("排放係數_kgCO2e_每單位", row.get("產品排放係數_kgCO2e_每單位", ""))
        else:
            kind = "能源／燃料"
            activity = row.get("使用量", "")
            unit = row.get("單位", "")
            factor = row.get("排放係數_kgCO2e_每單位", "")

        rows.append({
            "排放範疇": row.get("排放範疇", ""),
            "資料狀態": row.get("資料狀態", "原始資料"),
            "排放類別": kind,
            "排放源": item,
            "資料期間": row.get("資料期間", ""),
            "活動數據": activity,
            "單位": unit,
            "排放係數（kgCO₂e／單位）": factor,
            "排放量（kgCO₂e）": amount,
            "係數來源／備註": row.get("排放係數來源", row.get("冷媒係數來源", "")),
        })
    return pd.DataFrame(rows)


def dashboard_split(data, group_column):
    """將圖表資料拆成匯入原始資料與修改／新增資料兩組。"""
    if data.empty:
        return pd.DataFrame()
    temp = data.copy()
    temp["圖表資料組"] = temp.get("資料狀態", "原始資料").map(
        lambda value: "原始資料（匯入）" if str(value) == "原始資料" else "修改／新增資料"
    )
    result = temp.pivot_table(
        index=group_column,
        columns="圖表資料組",
        values="排放量（kgCO₂e）",
        aggfunc="sum",
        fill_value=0,
    )
    for column in ["原始資料（匯入）", "修改／新增資料"]:
        if column not in result.columns:
            result[column] = 0.0
    return result[["原始資料（匯入）", "修改／新增資料"]].sort_values(
        by=["原始資料（匯入）", "修改／新增資料"], ascending=False
    )


# ==========================================================
# 3. Excel 匯出／照片壓縮
# ==========================================================
def export_excel():
    if not st.session_state.records:
        return None

    output = BytesIO()
    records = [normalize_record(r) for r in st.session_state.records]
    df = pd.DataFrame(records)
    scope1 = df[df["排放範疇"] == "範疇一－直接排放"].copy()
    scope2 = df[df["排放範疇"] == "範疇二－能源間接排放"].copy()
    scope3 = df[df["排放範疇"] == "範疇三－其他間接排放"].copy()
    other = df[~df["排放範疇"].isin(["範疇一－直接排放", "範疇二－能源間接排放", "範疇三－其他間接排放"])].copy()
    emissions = emission_dataframe(records)
    e1 = emissions[emissions["排放範疇"] == "範疇一－直接排放"] if not emissions.empty else pd.DataFrame()
    e2 = emissions[emissions["排放範疇"] == "範疇二－能源間接排放"] if not emissions.empty else pd.DataFrame()
    e3 = emissions[emissions["排放範疇"] == "範疇三－其他間接排放"] if not emissions.empty else pd.DataFrame()
    photos = pd.DataFrame([
        {"照片名稱": p["name"], "檔案大小（KB）": round(len(p["data"]) / 1024, 2), "檔案類型": p["type"]}
        for p in st.session_state.uploaded_photos.values()
    ])
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for data, name in [
            (df, "全部活動數據"), (scope1, "範疇一_直接排放"),
            (scope2, "範疇二_能源間接排放"), (scope3, "範疇三_其他間接排放"),
            (other, "其他基本資料"),
            (e1, "範疇一排放明細"), (e2, "範疇二排放明細"), (e3, "範疇三排放明細"),
            (photos, "照片清單"),
        ]:
            data.to_excel(writer, index=False, sheet_name=name)
    return output.getvalue()


def make_photo_zip():
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for photo in st.session_state.uploaded_photos.values():
            archive.writestr(photo["name"], photo["data"])
    return output.getvalue()


# ==========================================================
# 4. 匯入 Excel：同時還原紀錄與畫面欄位
# ==========================================================
def load_existing_excel(uploaded_file):
    try:
        uploaded_file.seek(0)
        book = pd.ExcelFile(uploaded_file)
        sheet = next((s for s in ["全部活動數據", "活動數據"] if s in book.sheet_names), None)
        if not sheet:
            st.error("找不到「全部活動數據」或「活動數據」工作表。")
            return False

        df = pd.read_excel(uploaded_file, sheet_name=sheet).fillna("")
        records = [normalize_record(r) for r in df.to_dict("records")]
        for row in records:
            row["資料狀態"] = "原始資料" if not row.get("資料狀態") else str(row["資料狀態"])
        if not records:
            st.warning("工作表中沒有可匯入的活動資料。")
            return False

        for row in records:
            start, end = parse_date(row.get("開始日期")), parse_date(row.get("結束日期"))
            if start and end and start.year == end.year:
                if row.get("登錄方式") == "年度登錄" or not row.get("月份"):
                    row["年度"] = start.year
                    row["月份"] = ""
                    row["資料期間"] = f"{start.year}年度"

        st.session_state.records = records
        first = records[0]
        company = st.session_state.company_info
        for field in company:
            if field in first:
                company[field] = first.get(field, "")
        st.session_state.industry = first.get("產業類別", st.session_state.industry)

        starts = [parse_date(r.get("開始日期")) for r in records]
        ends = [parse_date(r.get("結束日期")) for r in records]
        starts = [d for d in starts if d]
        ends = [d for d in ends if d]
        if starts:
            safe_widget_value("activity_start_date", min(starts))
        if ends:
            safe_widget_value("activity_end_date", max(ends))

        industry = st.session_state.industry

        periodic_map = {
            "電費帳單": (f"{industry}_electricity", "度（kWh）"),
            "瓦斯帳單（桶裝瓦斯／LPG）": (f"{industry}_gas", "公斤（kg）"),
            "天然氣帳單": (f"{industry}_natural_gas", "立方公尺（m³）"),
            "92 無鉛汽油": (f"{industry}_fuel_0", "公升（L）"),
            "95 無鉛汽油": (f"{industry}_fuel_1", "公升（L）"),
            "98 無鉛汽油": (f"{industry}_fuel_2", "公升（L）"),
            "柴油": (f"{industry}_fuel_3", "公升（L）"),
            "柴油公務車": (f"{industry}_diesel_vehicle", "公升（L）"),
            "柴油發電機": (f"{industry}_diesel_generator", "公升（L）"),
        }
        grouped = {}
        for row in records:
            if row.get("資料類別") == "能源／燃料使用":
                grouped.setdefault(row.get("項目名稱", ""), []).append(row)

        for item, rows in grouped.items():
            if item not in periodic_map:
                continue
            prefix, default_unit = periodic_map[item]
            row = rows[-1]
            mode = row.get("登錄方式") or ("每月登錄" if row.get("月份") else "年度登錄")
            year = int(as_float(row.get("年度"), date.today().year))
            month = int(as_float(row.get("月份"), 1))
            safe_widget_value(f"{prefix}_mode", mode if mode in ["每月登錄", "年度登錄"] else "年度登錄")
            safe_widget_value(f"{prefix}_year", year)
            safe_widget_value(f"{prefix}_month", min(max(month, 1), 12))
            safe_widget_value(f"{prefix}_amount", as_float(row.get("使用量")))
            safe_widget_value(f"{prefix}_unit", row.get("單位") or default_unit)
            if item == "天然氣帳單":
                source = str(row.get("排放係數來源", ""))
                choice = "NG2（液化天然氣）" if "NG2" in source else "NG1（一般管線天然氣）"
                safe_widget_value(f"{prefix}_factor_choice", choice)

        equipment_rows = [r for r in records if r.get("資料類別") == "設備基本資料"]
        for row in equipment_rows:
            item = str(row.get("項目名稱", ""))
            if item not in EQUIPMENT:
                continue
            safe_widget_value(f"{industry}_equipment_quantity_{item}", int(as_float(row.get("設備數量"))))
            safe_widget_value(f"{industry}_equipment_brand_{item}", str(row.get("廠牌", "")))
            safe_widget_value(f"{industry}_equipment_model_{item}", str(row.get("型號", "")))
            safe_widget_value(f"{industry}_equipment_purchase_{item}", parse_date(row.get("購入日期")))
            if item in REFRIGERANT_EQUIPMENT:
                refrigerant = str(row.get("冷媒種類", "")).strip()
                choice = refrigerant if refrigerant in REFRIGERANTS else ("其他" if refrigerant else REFRIGERANTS[0])
                safe_widget_value(f"{industry}_refrigerant_{item}", choice)
                if choice == "其他":
                    safe_widget_value(f"{industry}_custom_refrigerant_{item}", refrigerant)
                safe_widget_value(f"{industry}_refrigerant_amount_{item}", as_float(row.get("每台冷媒填充量_kg")))
                safe_widget_value(f"{industry}_refrigerant_release_{item}", as_float(row.get("盤查期間實際補充逸散量_kg")))

        for row in records:
            if row.get("資料類別") != "消防設備":
                continue
            item = row.get("項目名稱")
            if item not in EXTINGUISHERS:
                continue
            idx = EXTINGUISHERS.index(item)
            safe_widget_value(f"{industry}_extinguisher_quantity_{idx}", int(as_float(row.get("數量"))))
            safe_widget_value(f"{industry}_extinguisher_release_{idx}", as_float(row.get("盤查期間實際噴放補充量_kg")))
            if item == "潔淨滅火器":
                safe_widget_value(f"{industry}_extinguisher_gwp_{idx}", as_float(row.get("GWP100")))

        for row in records:
            if row.get("資料類別") == "相關用品" and "潤滑劑" in str(row.get("項目名稱", "")):
                safe_widget_value(f"{industry}_lubricant_amount", as_float(row.get("使用量")))
                safe_widget_value(f"{industry}_lubricant_unit", row.get("單位") or "瓶")
                safe_widget_value(f"{industry}_lubricant_factor", as_float(row.get("產品排放係數_kgCO2e_每單位")))
                safe_widget_value(f"{industry}_lubricant_source", str(row.get("排放係數來源", "")))

        for category, count_key, prefix in [
            ("公務車", "vehicle_count", f"{industry}_vehicle"),
            ("私有車", "private_vehicle_count", f"{industry}_private_vehicle"),
        ]:
            vehicles = [r for r in records if r.get("資料類別") == category]
            if vehicles:
                st.session_state[count_key] = len(vehicles)
                for idx, row in enumerate(vehicles):
                    safe_widget_value(f"{prefix}_name_{idx}", row.get("項目名稱", f"{category} {idx + 1}"))
                    safe_widget_value(f"{prefix}_quantity_{idx}", int(as_float(row.get("數量"), 1)) or 1)
                    safe_widget_value(f"{prefix}_purchase_{idx}", parse_date(row.get("購入日期")))
                    fuel = row.get("能源種類", "92 無鉛汽油")
                    options = ["92 無鉛汽油", "95 無鉛汽油", "98 無鉛汽油", "柴油", "電力", "油電混合", "其他"]
                    safe_widget_value(f"{prefix}_fuel_{idx}", fuel if fuel in options else "其他")

        st.session_state.editor_version += 1
        st.success(f"成功匯入 {len(records)} 筆紀錄，並還原可對應的輸入欄位。")
        return True
    except Exception as exc:
        st.error(f"讀取 Excel 失敗：{exc}")
        return False


# ==========================================================
# 5. 登錄元件
# ==========================================================
def render_periodic_input(
    item, default_unit, prefix, live_rows,
    factor=None, source="", unit_options=None, factor_options=None,
    factor_by_year=None,
):
    st.markdown(f"#### {item}")
    default_mode = "年度登錄" if st.session_state.entry_mode == "new_annual" else "每月登錄"
    mode = st.radio(
        "登錄方式", ["每月登錄", "年度登錄"],
        index=["每月登錄", "年度登錄"].index(default_mode),
        horizontal=True, key=f"{prefix}_mode",
    )
    c1, c2, c3 = st.columns(3)
    with c1:
        year = st.number_input(
            "資料年度", 2000, 2100,
            value=int(st.session_state.get(f"{prefix}_year", date.today().year)),
            key=f"{prefix}_year",
        )
    month = None
    if mode == "每月登錄":
        with c2:
            month = st.selectbox("資料月份", list(range(1, 13)), key=f"{prefix}_month")
    with c3:
        amount = st.number_input("使用量", min_value=0.0, step=1.0, key=f"{prefix}_amount")
    if unit_options:
        unit = st.selectbox("使用量單位", unit_options, key=f"{prefix}_unit")
    else:
        unit = st.text_input("使用量單位", value=default_unit, key=f"{prefix}_unit")

    if factor_options:
        choice = st.selectbox("天然氣供氣類型", list(factor_options), key=f"{prefix}_factor_choice")
        factor, source = factor_options[choice]["factor"], factor_options[choice]["source"]

    if factor_by_year:
        eligible = [y for y in factor_by_year if y <= int(year)]
        if eligible:
            selected = max(eligible)
            factor, source = factor_by_year[selected]
            if int(year) > selected:
                source += f"；資料年度 {year} 尚無新係數，暫採 {selected} 年係數"
        else:
            factor, source = None, "尚無適用係數"

    period = f"{int(year)}年{month}月" if mode == "每月登錄" else f"{int(year)}年度"
    calculated = amount * factor if amount > 0 and factor is not None else None
    if calculated is not None:
        st.success(f"目前排放量估算：**{calculated:,.3f} kgCO₂e**")
        st.caption(f"排放係數：{factor:.6f} kgCO₂e／{unit}")
        live_rows.append({
            "排放範疇": "範疇二－能源間接排放" if item == "電費帳單" else "範疇一－直接排放",
            "排放源": item, "資料期間": period, "活動數據": amount,
            "單位": unit, "排放係數": factor, "排放量": calculated, "係數來源": source,
        })
    elif amount > 0:
        st.warning("目前沒有適用的排放係數。")

    if st.button(f"儲存{item}", key=f"{prefix}_save"):
        if amount <= 0:
            st.warning("請輸入大於 0 的使用量。")
            return
        add_record(
            "能源／燃料使用", item,
            登錄方式=mode, 年度=int(year), 月份=month or "",
            資料期間=period, 使用量=float(amount), 單位=unit,
            排放係數_kgCO2e_每單位=float(factor) if factor is not None else "",
            估算排放量_kgCO2e=float(calculated) if calculated is not None else "",
            排放係數來源=source,
        )
        st.success(f"{item}資料已儲存！")


def render_single_vehicle_form(title, idx, prefix):
    """渲染單一車輛的填寫表單"""
    fuels = ["92 無鉛汽油", "95 無鉛汽油", "98 無鉛汽油", "柴油", "電力", "油電混合", "其他"]
    name_default = f"{title} {idx + 1}"
    st.markdown(f"##### {name_default}")
    name = st.text_input("車輛名稱／編號", value=name_default, key=f"{prefix}_name_{idx}")
    c1, c2, c3 = st.columns(3)
    with c1:
        quantity = st.number_input("車輛數量（台）", min_value=1, value=1, key=f"{prefix}_quantity_{idx}")
    with c2:
        purchase = st.date_input("購入日期", value=None, format="YYYY/MM/DD", key=f"{prefix}_purchase_{idx}")
    with c3:
        fuel = st.selectbox("車輛能源種類", fuels, key=f"{prefix}_fuel_{idx}")
    if purchase:
        st.info(f"已使用年限：{calc_used_years(purchase)} 年")
    if st.button(f"儲存{name_default}", key=f"{prefix}_save_{idx}"):
        if not name.strip():
            st.warning("請輸入車輛名稱或編號。")
        elif not purchase:
            st.warning("請選擇購入日期。")
        else:
            add_record(
                title, name.strip(), 數量=quantity, 單位="台",
                能源種類=fuel, 購入日期=purchase.strftime("%Y/%m/%d"),
                已使用年限_年=calc_used_years(purchase),
            )
            st.success(f"{name}資料已儲存！")


# ==========================================================
# 6. 樣式（全面確保淺底黑字，杜絕黑色背景欄位）
# ==========================================================
st.markdown("""
<style>
/* 全站背景與版面 */
.stApp {background:#F4F6F2 !important; color:#000000 !important;}
.block-container {padding-top:2rem;padding-bottom:2rem;max-width:1400px}

/* 全站文字統一黑色 */
.stApp, .stApp p, .stApp span, .stApp label, .stApp li,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6,
.stApp [data-testid="stMarkdownContainer"],
.stApp [data-testid="stCaptionContainer"],
.stApp [data-testid="stWidgetLabel"],
.stApp [data-testid="stMetricLabel"],
.stApp [data-testid="stMetricValue"],
.stApp [data-testid="stDataFrame"], .stApp [data-testid="stTable"],
.stApp [data-testid="stAlert"] {color:#000000 !important;}

/* 保留原有區塊配色，文字改黑色 */
.main-title {font-size:40px;font-weight:800;color:#000000 !important;text-align:center}
.sub-title {font-size:21px;color:#000000 !important;text-align:center;margin-bottom:30px}
.policy-box {background:#E7EDE6;border-left:7px solid #6E8B73;border-radius:12px;
padding:25px 30px;margin:20px 0 35px;font-size:21px;line-height:2;color:#000000 !important}
.policy-box a {color:#000000 !important;font-weight:bold;text-decoration:underline}
.page-title {font-size:34px;font-weight:800;color:#000000 !important;margin-bottom:20px}
.section-title {font-size:23px;font-weight:700;color:#000000 !important;margin:10px 0 15px}
.company-info {background:#E7EDE6;border-radius:10px;padding:15px 20px;margin-bottom:20px;color:#000000 !important;font-size:17px}
.ai-helper-box {
    background:#FFFFFF;border:1px solid #6E8B73;border-radius:12px;
    padding:16px 20px;margin-bottom:20px;color:#000000 !important;
}
.ai-helper-box a {
    color:#000000 !important;font-weight:700;text-decoration:underline;margin-right:16px;
}

/* 儲存／狀態提示訊息與表格容器：一律淺色底黑字，杜絕深色/黑色底 */
div[data-testid="stAlert"],
div[data-testid="stAlert"] > div,
div[data-testid="stAlertContainer"] {
    background-color: #EBF5FB !important;
    color: #000000 !important;
    border-color: #7FB3D5 !important;
}
div[data-testid="stAlert"] *,
div[data-testid="stAlertContainer"] * {
    color: #000000 !important;
    fill: #000000 !important;
}
div[data-testid="stDataFrame"],
div[data-testid="stDataFrame"] > div,
div[data-testid="stTable"],
div[data-testid="stTable"] table,
div[data-testid="stTable"] th,
div[data-testid="stTable"] td {
    background-color: #FFFFFF !important;
    color: #000000 !important;
}

/* 表單輸入欄位與容器：一律淺底黑字，杜絕深色/黑色底 */
div[data-testid="stTextInput"] div[data-baseweb="input"],
div[data-testid="stNumberInput"] div[data-baseweb="input"],
div[data-testid="stDateInput"] div[data-baseweb="input"],
div[data-testid="stTextArea"] div[data-baseweb="textarea"],
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stDateInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
div[data-testid="stMultiSelect"] div[data-baseweb="select"] > div {
    background-color: #EBF5FB !important;
    color: #000000 !important;
    -webkit-text-fill-color: #000000 !important;
    border-color: #9EC5E5 !important;
}

/* 日期選擇器（stDateInput）輸入框、圖示與彈出月曆面板改為淺色底黑字 */
div[data-testid="stDateInput"],
div[data-testid="stDateInput"] > div,
div[data-testid="stDateInput"] > div > div,
div[data-testid="stDateInput"] div[data-baseweb="base-input"],
div[data-testid="stDateInput"] div[data-baseweb="input"],
div[data-testid="stDateInput"] div[data-baseweb="input"] > div,
div[data-testid="stDateInput"] input,
div[data-testid="stDateInput"] input:focus,
div[data-testid="stDateInput"] input:disabled {
    background-color: #EBF5FB !important;
    background: #EBF5FB !important;
    color: #000000 !important;
    -webkit-text-fill-color: #000000 !important;
    border-color: #9EC5E5 !important;
}
div[data-testid="stDateInput"] svg,
div[data-testid="stDateInput"] button svg {
    fill: #000000 !important;
    color: #000000 !important;
}

/* 首頁三張產業圖片統一尺寸與裁切比例（涵蓋所有包覆層） */
div[data-testid="stImage"],
div[data-testid="stImage"] > div,
div[data-testid="stImage"] > div > div,
div[data-testid="stImage"] > div > div > picture,
div[data-testid="stImage"] picture,
div[data-testid="stImage"] img {
    width: 100% !important;
    min-width: 100% !important;
    max-width: 100% !important;
    height: 240px !important;
    min-height: 240px !important;
    max-height: 240px !important;
    aspect-ratio: 16 / 9 !important;
    object-fit: cover !important;
    object-position: center !important;
    border-radius: 12px !important;
    display: block !important;
}
div[data-testid="stDateInput"] button svg {
    fill: #000000 !important;
    color: #000000 !important;
}
div[data-baseweb="calendar"],
div[data-baseweb="calendar"] > div,
div[data-baseweb="calendar"] table,
div[data-baseweb="calendar"] th,
div[data-baseweb="calendar"] td,
div[data-baseweb="calendar"] button,
div[data-baseweb="calendar"] span,
div[data-baseweb="calendar"] div {
    background-color: #FFFFFF !important;
    color: #000000 !important;
    fill: #000000 !important;
}
div[data-baseweb="calendar"] [aria-selected="true"],
div[data-baseweb="calendar"] button[aria-selected="true"] {
    background-color: #89CFF0 !important;
    color: #000000 !important;
    font-weight: 700 !important;
}
div[data-baseweb="calendar"] td:hover,
div[data-baseweb="calendar"] button:hover {
    background-color: #D6EAF8 !important;
    color: #000000 !important;
}

/* 數字增減按鈕 (+/-) 改為淺色底黑字 */
div[data-testid="stNumberInput"] button {
    background-color: #D6EAF8 !important;
    color: #000000 !important;
    border-color: #9EC5E5 !important;
}
div[data-testid="stNumberInput"] button svg {
    fill: #000000 !important;
}

/* 下拉選單展開列表 (Popover / Menu) 淺白底黑字 */
div[data-baseweb="popover"],
div[data-baseweb="popover"] ul,
div[data-baseweb="menu"],
ul[role="listbox"],
ul[role="listbox"] li {
    background-color: #FFFFFF !important;
    color: #000000 !important;
}
ul[role="listbox"] li:hover,
ul[role="listbox"] li[aria-selected="true"] {
    background-color: #D6EAF8 !important;
    color: #000000 !important;
}

/* 檔案上傳區塊淺色底黑字 */
section[data-testid="stFileUploaderDropzone"] {
    background-color: #FFFFFF !important;
    color: #000000 !important;
    border: 1px dashed #6E8B73 !important;
}
section[data-testid="stFileUploaderDropzone"] * {
    color: #000000 !important;
}

/* 摺疊面板 (Expander) 標題與內容區淺色底黑字 */
div[data-testid="stExpander"] details {
    background-color: #FFFFFF !important;
    border: 1px solid #D8E0D7 !important;
    border-radius: 10px !important;
}
div[data-testid="stExpander"] summary {
    background-color: #E7EDE6 !important;
    color: #000000 !important;
}
div[data-testid="stExpander"] summary * {
    color: #000000 !important;
}

/* 下拉選單與單選框文字強制黑色 */
div[data-testid="stSelectbox"] span,
div[data-testid="stSelectbox"] div,
div[data-testid="stSelectbox"] svg,
div[data-testid="stMultiSelect"] span,
div[data-testid="stRadio"] label,
div[data-testid="stRadio"] p,
div[data-testid="stCheckbox"] label,
[data-testid="stWidgetLabel"],
[data-testid="stWidgetLabel"] * {
    color: #000000 !important;
    fill: #000000 !important;
}

/* 操作按鈕保留深綠底白字（唯獨檔案上傳瀏覽按鈕除外） */
div.stButton > button,
div.stDownloadButton > button,
div[data-testid="stFormSubmitButton"] button {
    background: #6E8B73 !important;
    color: #FFFFFF !important;
    border-radius: 8px;
    border: 0;
    padding: 10px 22px;
    font-size: 17px;
    font-weight: 600;
}
div.stButton > button:hover,
div.stDownloadButton > button:hover,
div[data-testid="stFormSubmitButton"] button:hover {
    background: #526F58 !important;
    color: #FFFFFF !important;
}
div.stButton > button *,
div.stDownloadButton > button *,
div[data-testid="stFormSubmitButton"] button * {
    color: #FFFFFF !important;
}

/* KPI 指標卡與儀表板 */
[data-testid="stMetric"] label, [data-testid="stMetric"] label p,
[data-testid="stMetricValue"], [data-testid="stMetricValue"] div {color:#000000 !important;}
[data-testid="stMetric"] {background:#FFFFFF;border:1px solid #D8E0D7;border-radius:12px;padding:14px 16px;}
.dashboard-card {background:#FFFFFF;border:1px solid #D8E0D7;border-radius:12px;padding:16px 18px;margin-bottom:12px;}
</style>
""", unsafe_allow_html=True)


# ==========================================================
# 7. 首頁
# ==========================================================
if st.session_state.page == "home":
    st.markdown('<div class="main-title">🌱 ESG 產業數據管理平台</div>', unsafe_allow_html=True)
    st.markdown('<div class="sub-title">產業活動數據登錄與管理系統</div>', unsafe_allow_html=True)
    st.markdown("""
    <div class="policy-box">
    臺灣的國家碳足跡政策以《氣候變遷因應法》為法源基礎，結合
    <a href="https://www.ey.gov.tw/Page/5A8A0CB5B41DA11E/7a65a06e-3f71-4c68-b368-85549fbca5d1" target="_blank">臺灣2050淨零排放</a>
    路徑與
    <a href="https://www.cca.gov.tw/affairs/response-policies/carbon-reduction-targets/25352.html" target="_blank">國家減碳新目標專區</a>，
    推動低碳生產與綠色消費。
    </div>
    """, unsafe_allow_html=True)
    st.markdown('<div style="font-size:27px;font-weight:800;color:#000000;text-align:center;margin-bottom:25px">請選擇產業類別</div>', unsafe_allow_html=True)
    cols = st.columns(3, gap="large")
    for col, industry in zip(cols, INDUSTRIES):
        with col:
            st.image(INDUSTRY_IMAGES[industry], use_container_width=True)
            st.markdown(f'<div style="text-align:center;font-size:26px;font-weight:800;color:#000000;padding:15px;background:white;border-radius:10px">{industry}</div>', unsafe_allow_html=True)
            if st.button(f"選擇 {industry}", key=f"select_{industry}", use_container_width=True):
                st.session_state.industry = industry
                st.session_state.page = "company"
                st.session_state.entry_mode = "normal"
                st.rerun()


# ==========================================================
# 8. 公司基本資料
# ==========================================================
elif st.session_state.page == "company":
    st.markdown('<div class="page-title">🏢 公司基本資料</div>', unsafe_allow_html=True)
    st.info(f"目前選擇產業：{st.session_state.industry}")
    left, right = st.columns([1, 2.2])
    with left:
        st.markdown("### 📂 資料操作")
        if st.button("新增全年度提報第一筆", use_container_width=True):
            if not st.session_state.company_info["事業名稱"]:
                st.warning("請先填寫並儲存公司資料。")
            else:
                st.session_state.entry_mode = "new_annual"
                st.session_state.page = "activity"
                st.rerun()
        st.divider()
        st.markdown("#### 修改既有資料")
        uploaded = st.file_uploader("上傳先前匯出的 ESG Excel", type=["xlsx"], key="existing_excel_uploader")
        if uploaded is not None and st.button("讀取既有資料", use_container_width=True):
            if load_existing_excel(uploaded):
                st.session_state.entry_mode = "edit"
                st.session_state.page = "activity"
                st.rerun()
        if st.session_state.records:
            st.success(f"目前系統已有 {len(st.session_state.records)} 筆資料")
            if st.button("直接修改目前資料", use_container_width=True):
                st.session_state.entry_mode = "edit"
                st.session_state.page = "activity"
                st.rerun()
        else:
            st.info("尚未載入既有資料。")

    with right:
        company = st.session_state.company_info
        st.markdown('<div class="section-title">請填寫事業基本資訊</div>', unsafe_allow_html=True)
        with st.form("company_form"):
            st.markdown("### 一、事業資料")
            c1, c2 = st.columns(2)
            name = c1.text_input("事業名稱", value=company["事業名稱"])
            tax = c2.text_input("統一編號", value=company["統一編號"])
            responsible = st.text_input("負責人姓名", value=company["負責人姓名"])
            st.divider()
            st.markdown("### 二、聯絡人資料")
            c3, c4 = st.columns(2)
            contact = c3.text_input("聯絡人姓名", value=company["聯絡人姓名"])
            phone = c3.text_input("聯絡人電話", value=company["聯絡人電話"])
            fax = c3.text_input("聯絡人傳真", value=company["聯絡人傳真"])
            email = c4.text_input("聯絡人電子信箱", value=company["聯絡人電子信箱"])
            submitted = st.form_submit_button("儲存公司資料", use_container_width=True)
            if submitted:
                if not name.strip():
                    st.warning("請填寫事業名稱。")
                else:
                    st.session_state.company_info = {
                        "事業名稱": name.strip(), "統一編號": tax.strip(),
                        "負責人姓名": responsible.strip(), "聯絡人姓名": contact.strip(),
                        "聯絡人電話": phone.strip(), "聯絡人電子信箱": email.strip(),
                        "聯絡人傳真": fax.strip(),
                    }
                    st.success("公司資料已儲存！")
    st.divider()
    if st.button("← 返回首頁"):
        st.session_state.page, st.session_state.industry = "home", ""
        st.rerun()

    st.divider()
    st.markdown('<div class="section-title">🤖 AI 客服小幫手（串接碳排放源 API）</div>', unsafe_allow_html=True)
    st.markdown(f"""
    <div class="ai-helper-box">
        <b>快速連結：</b>
        <a href="{EMISSION_API_PORTAL_URL}" target="_blank">🌐 碳排放源 API（環境部碳足跡排放係數資料集）</a>
        <a href="{EMISSION_API_GUIDE_URL}" target="_blank">📖 碳排放源 API 串接說明</a>
    </div>
    """, unsafe_allow_html=True)

    with st.expander("展開 AI 客服小幫手與碳排放源 API 查詢", expanded=False):
        c_api1, c_api2 = st.columns([2, 1])
        with c_api1:
            api_url_input = st.text_input(
                "碳排放源 API 網址",
                value=st.session_state.get("emission_api_url", DEFAULT_EMISSION_API_URL),
                key="company_emission_api_url",
            )
        with c_api2:
            api_key_input = st.text_input(
                "API 金鑰（選填）",
                value=st.session_state.get("emission_api_key", ""),
                type="password",
                key="company_emission_api_key",
            )
        st.session_state.emission_api_url = api_url_input
        st.session_state.emission_api_key = api_key_input

        search_kw = st.text_input(
            "查詢碳排放源關鍵字",
            placeholder="例如：汽油、電力、化糞池、廢棄物、大客車",
            key="ai_emission_search_kw",
        )
        src_df, src_msg = query_emission_source_api(
            keyword=search_kw,
            api_url=api_url_input,
            api_key=api_key_input,
            limit=30,
        )
        st.caption(f"📡 {src_msg}")
        if not src_df.empty:
            st.dataframe(src_df.head(15), use_container_width=True, hide_index=True)

        render_ai_helper_chat(src_df)


# ==========================================================
# 9. 活動數據登錄（採用下拉式選單選擇項目後展開欄位）
# ==========================================================
elif st.session_state.page == "activity":
    industry, company = st.session_state.industry, st.session_state.company_info
    if st.button("← 返回公司基本資料"):
        st.session_state.page = "company"
        st.rerun()

    st.markdown(f'<div class="page-title">📋 {industry}－活動數據登錄</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="company-info"><b>事業名稱：</b>{company["事業名稱"] or "尚未填寫"}　<b>統一編號：</b>{company["統一編號"] or "尚未填寫"}</div>', unsafe_allow_html=True)
    if st.session_state.entry_mode == "new_annual":
        st.info("目前模式：新增全年度提報第一筆")
    elif st.session_state.entry_mode == "edit":
        st.info("目前模式：修改既有資料")

    # ------------------------------------------------------
    # 一、資料日期區間
    # ------------------------------------------------------
    st.markdown('<div class="section-title">一、資料日期區間</div>', unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        start = st.date_input("開始日期", value=st.session_state.get("activity_start_date", date(date.today().year, 1, 1)), format="YYYY/MM/DD", key="activity_start_date")
    with c2:
        end = st.date_input("結束日期", value=st.session_state.get("activity_end_date", date(date.today().year, 12, 31)), format="YYYY/MM/DD", key="activity_end_date")
    if start > end:
        st.error("開始日期不可晚於結束日期。")

    live_rows, unknown_refrigerants = [], []

    # ------------------------------------------------------
    # 二、能源帳單（下拉式選單選擇後顯示）
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">二、能源帳單</div>', unsafe_allow_html=True)
    bill_options = ["請選擇要填寫的能源帳單...", "電費帳單", "瓦斯帳單（桶裝瓦斯／LPG）", "天然氣帳單"]
    selected_bill = st.selectbox("選擇能源帳單項目", bill_options, key=f"{industry}_bill_selector")

    if selected_bill == "電費帳單":
        render_periodic_input("電費帳單", "度（kWh）", f"{industry}_electricity", live_rows, factor_by_year=ELECTRICITY_FACTORS)
    elif selected_bill == "瓦斯帳單（桶裝瓦斯／LPG）":
        render_periodic_input(
            "瓦斯帳單（桶裝瓦斯／LPG）", "公斤（kg）", f"{industry}_gas", live_rows,
            fuel_factor("LPG_kg"), FUEL_PARAMETERS["LPG_kg"][6], ["公斤（kg）"]
        )
    elif selected_bill == "天然氣帳單":
        render_periodic_input(
            "天然氣帳單", "立方公尺（m³）", f"{industry}_natural_gas", live_rows,
            unit_options=["立方公尺（m³）"],
            factor_options={
                "NG1（一般管線天然氣）": {"factor": fuel_factor("NG1_m3"), "source": FUEL_PARAMETERS["NG1_m3"][6]},
                "NG2（液化天然氣）": {"factor": fuel_factor("NG2_m3"), "source": FUEL_PARAMETERS["NG2_m3"][6]},
            }
        )

    # ------------------------------------------------------
    # 三、空調與設備（下拉式選單選擇設備名稱後才秀出填寫欄位）
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">三、空調與設備</div>', unsafe_allow_html=True)
    st.caption("請先從下拉式選單選擇設備名稱，系統將展開對應的填寫欄位（冷氣、冰箱、中央空調及冰水主機另可登錄冷媒資料）。")
    equipment_list = [e for e in EQUIPMENT if not (industry == "便利商店" and e == "熱水器")]
    selected_equipment = st.selectbox(
        "選擇設備名稱",
        ["請選擇設備名稱..."] + equipment_list,
        key=f"{industry}_equipment_selector"
    )

    if selected_equipment != "請選擇設備名稱...":
        item = selected_equipment
        st.markdown(f"#### {item}－資料填寫")
        if st.button(f"＋ 新購／新增一筆{item}（清空目前欄位）", key=f"{industry}_new_purchase_{item}"):
            reset_values = {
                f"{industry}_equipment_quantity_{item}": 0,
                f"{industry}_equipment_brand_{item}": "",
                f"{industry}_equipment_model_{item}": "",
                f"{industry}_equipment_purchase_{item}": None,
            }
            if item in REFRIGERANT_EQUIPMENT:
                reset_values.update({
                    f"{industry}_refrigerant_{item}": REFRIGERANTS[0],
                    f"{industry}_custom_refrigerant_{item}": "",
                    f"{industry}_refrigerant_amount_{item}": 0.0,
                    f"{industry}_refrigerant_release_{item}": 0.0,
                })
            for state_key, state_value in reset_values.items():
                st.session_state[state_key] = state_value
            st.rerun()

        a, b = st.columns(2)
        with a:
            qty = st.number_input("設備數量（台）", min_value=0, step=1, key=f"{industry}_equipment_quantity_{item}")
            brand = st.text_input("廠牌", key=f"{industry}_equipment_brand_{item}")
        with b:
            model = st.text_input("型號", key=f"{industry}_equipment_model_{item}")
            purchase = st.date_input("購入日期", value=None, format="YYYY/MM/DD", key=f"{industry}_equipment_purchase_{item}")
        used = calc_used_years(purchase)
        if purchase:
            st.info(f"已使用年限：{used} 年")

        refrigerant, refrigerant_amount, release, gwp = "", 0.0, 0.0, None
        if item in REFRIGERANT_EQUIPMENT:
            st.markdown("**冷媒資料**")
            a, b = st.columns(2)
            with a:
                selected_ref = st.selectbox("冷媒種類", REFRIGERANTS, key=f"{industry}_refrigerant_{item}")
                refrigerant = st.text_input("請輸入冷媒種類", key=f"{industry}_custom_refrigerant_{item}") if selected_ref == "其他" else selected_ref
            with b:
                refrigerant_amount = st.number_input("每台冷媒填充量（kg）", min_value=0.0, step=0.1, key=f"{industry}_refrigerant_amount_{item}")
            release = st.number_input(
                "盤查期間實際補充／逸散量（kg）", min_value=0.0, step=0.1,
                help="請依冷媒補充紀錄、維修紀錄或質量平衡資料填寫。",
                key=f"{industry}_refrigerant_release_{item}"
            )
            total_charge = qty * refrigerant_amount
            if qty and refrigerant_amount:
                st.info(f"設備冷媒總填充量（存量）：{total_charge:.2f} kg")
            gwp = REFRIGERANT_GWP.get(refrigerant.strip().upper())
            if release > 0 and gwp is not None:
                st.success(f"冷媒排放量估算：**{release * gwp:,.3f} kgCO₂e**")
            elif release > 0 and refrigerant:
                unknown_refrigerants.append(refrigerant)
                st.warning("此冷媒尚無已核對的 GWP 值。")
            st.caption("冷媒存量不等於年度排放量；排放量以實際補充／逸散量計算。")

        if st.button(f"儲存{item}資料", key=f"{industry}_save_equipment_{item}"):
            if qty <= 0:
                st.warning("請輸入設備數量。")
            elif item in REFRIGERANT_EQUIPMENT and not refrigerant.strip():
                st.warning("請選擇或輸入冷媒種類。")
            else:
                add_record(
                    "設備基本資料", item, 設備數量=qty, 廠牌=brand.strip(), 型號=model.strip(),
                    冷媒種類=refrigerant,
                    每台冷媒填充量_kg=refrigerant_amount if item in REFRIGERANT_EQUIPMENT else "",
                    冷媒總填充量_kg=qty * refrigerant_amount if item in REFRIGERANT_EQUIPMENT else "",
                    盤查期間實際補充逸散量_kg=release if item in REFRIGERANT_EQUIPMENT else "",
                    冷媒GWP100=gwp if gwp is not None else "",
                    冷媒估算排放量_kgCO2e=release * gwp if gwp is not None else "",
                    冷媒係數來源="IPCC AR6 GWP100" if gwp is not None else "",
                    購入日期=purchase.strftime("%Y/%m/%d") if purchase else "",
                    已使用年限_年=used,
                )
                st.success(f"{item}資料已儲存！")

    # ------------------------------------------------------
    # 四、消防設備與相關用品（下拉式選單選擇後顯示）
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">四、消防設備與相關用品</div>', unsafe_allow_html=True)
    fire_and_supply_options = ["請選擇消防設備或相關用品..."] + EXTINGUISHERS + ["防鏽潤滑劑（如 WD-40）"]
    selected_fire_item = st.selectbox("選擇消防設備或用品項目", fire_and_supply_options, key=f"{industry}_fire_selector")

    if selected_fire_item in EXTINGUISHERS:
        idx = EXTINGUISHERS.index(selected_fire_item)
        item = selected_fire_item
        st.markdown(f"#### {item}")
        st.caption("（如無使用不須計算）")
        qty = st.number_input(f"{item}數量（支）", min_value=0, step=1, key=f"{industry}_extinguisher_quantity_{idx}")
        release, agent_gwp = 0.0, None
        if item == "二氧化碳滅火器":
            release = st.number_input("盤查期間實際噴放／補充 CO₂ 量（kg）", min_value=0.0, step=0.1, key=f"{industry}_extinguisher_release_{idx}")
            agent_gwp = 1.0
        elif item == "潔淨滅火器":
            a, b = st.columns(2)
            with a:
                release = st.number_input("盤查期間實際噴放／補充藥劑量（kg）", min_value=0.0, step=0.1, key=f"{industry}_extinguisher_release_{idx}")
            with b:
                agent_gwp = st.number_input("藥劑 GWP100", min_value=0.0, step=1.0, key=f"{industry}_extinguisher_gwp_{idx}")
        else:
            st.caption("此類乾粉滅火器支數本身無法換算溫室氣體排放量。")
        if release > 0 and agent_gwp and agent_gwp > 0:
            st.success(f"排放量估算：**{release * agent_gwp:,.3f} kgCO₂e**")
        if st.button(f"儲存{item}", key=f"{industry}_save_extinguisher_{idx}"):
            if qty <= 0:
                st.warning("請輸入數量。")
            else:
                add_record(
                    "消防設備", item, 數量=qty, 單位="支",
                    盤查期間實際噴放補充量_kg=release if item in ["二氧化碳滅火器", "潔淨滅火器"] else "",
                    GWP100=agent_gwp if agent_gwp is not None else "",
                    估算排放量_kgCO2e=release * agent_gwp if release > 0 and agent_gwp else "",
                    排放係數來源="CO₂ GWP100=1" if item == "二氧化碳滅火器" else (
                        "使用者依藥劑型號／正式資料表輸入" if item == "潔淨滅火器" and agent_gwp else ""
                    ),
                )
                st.success(f"{item}已儲存！")

    elif selected_fire_item == "防鏽潤滑劑（如 WD-40）":
        st.markdown("#### 防鏽潤滑劑（如 WD-40）")
        a, b = st.columns(2)
        with a:
            l_amount = st.number_input("使用量", min_value=0.0, step=0.1, key=f"{industry}_lubricant_amount")
        with b:
            l_unit = st.selectbox("單位", ["瓶", "罐", "毫升", "公升"], key=f"{industry}_lubricant_unit")
        a, b = st.columns(2)
        with a:
            l_factor = st.number_input("產品排放係數（kgCO₂e／單位）", min_value=0.0, step=0.01, key=f"{industry}_lubricant_factor")
        with b:
            l_source = st.text_input("排放係數來源", placeholder="例如：產品碳足跡資料／供應商文件", key=f"{industry}_lubricant_source")
        l_emission = l_amount * l_factor if l_amount > 0 and l_factor > 0 else None
        if l_emission is not None:
            st.success(f"防鏽潤滑劑估算排放量：**{l_emission:,.3f} kgCO₂e**")
        if st.button("儲存防鏽潤滑劑", key=f"{industry}_save_lubricant"):
            if l_amount <= 0:
                st.warning("請輸入使用量。")
            else:
                add_record(
                    "相關用品", "防鏽潤滑劑（如 WD-40）",
                    使用量=l_amount, 單位=l_unit,
                    產品排放係數_kgCO2e_每單位=l_factor if l_factor > 0 else "",
                    估算排放量_kgCO2e=l_emission if l_emission is not None else "",
                    排放係數來源=l_source.strip(),
                )
                st.success("防鏽潤滑劑資料已儲存！")

    # ------------------------------------------------------
    # 五、燃料使用（下拉式選單選擇後顯示）
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">五、燃料使用</div>', unsafe_allow_html=True)
    fuel_keys = {"92 無鉛汽油": "gas92", "95 無鉛汽油": "gas95", "98 無鉛汽油": "gas98", "柴油": "diesel_stationary"}
    fuel_menu = ["請選擇燃料項目..."] + FUELS
    selected_fuel = st.selectbox("選擇燃料項目", fuel_menu, key=f"{industry}_fuel_selector")

    if selected_fuel in FUELS:
        idx = FUELS.index(selected_fuel)
        key = fuel_keys[selected_fuel]
        render_periodic_input(
            selected_fuel, "公升（L）", f"{industry}_fuel_{idx}", live_rows,
            fuel_factor(key), FUEL_PARAMETERS[key][6], ["公升（L）"]
        )

    # ------------------------------------------------------
    # 六、車輛資料（下拉式選單選擇車輛類別與車輛編號後顯示）
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">六、車輛資料</div>', unsafe_allow_html=True)
    st.caption("車輛基本資料歸類於範疇一。車輛數量及能源種類不直接換算排放量，實際排放量仍以燃料使用量計算，避免重複計算。")
    selected_vehicle_type = st.selectbox(
        "選擇車輛類別",
        ["請選擇車輛類別...", "公務車", "私有車"],
        key=f"{industry}_vehicle_type_selector"
    )

    if selected_vehicle_type in ["公務車", "私有車"]:
        count_key = "vehicle_count" if selected_vehicle_type == "公務車" else "private_vehicle_count"
        prefix = f"{industry}_vehicle" if selected_vehicle_type == "公務車" else f"{industry}_private_vehicle"

        col_v1, col_v2 = st.columns([2, 1])
        with col_v1:
            vehicle_options = [f"{selected_vehicle_type} {i + 1}" for i in range(st.session_state[count_key])]
            selected_vehicle_label = st.selectbox(
                f"選擇要填寫的{selected_vehicle_type}",
                vehicle_options,
                key=f"{prefix}_item_selector"
            )
        with col_v2:
            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            if st.button(f"＋ 新增一輛{selected_vehicle_type}", key=f"add_{prefix}"):
                st.session_state[count_key] += 1
                st.rerun()

        selected_idx = vehicle_options.index(selected_vehicle_label)
        render_single_vehicle_form(selected_vehicle_type, selected_idx, prefix)

    # ------------------------------------------------------
    # 飯店業（旅館業）專屬：範疇三間接排放計算（下拉式選單選擇後顯示）
    # ------------------------------------------------------
    if industry == "旅館業":
        st.divider()
        st.markdown('<div class="section-title">飯店業專屬－範疇三間接排放計算</div>', unsafe_allow_html=True)
        st.caption("針對飯店／旅館業營運特性，計算員工通勤、上游購買資本物品、銷售產品加工及營運廢棄物處理等範疇三間接排放量。")
        hotel_scope3_menu = [
            "請選擇範疇三計算項目...",
            "員工通勤碳排放量",
            "上游購買的資本物品產生排放量",
            "銷售產品加工產生的排放量",
            "營運廢棄物處理",
        ]
        selected_hotel_scope3 = st.selectbox(
            "選擇飯店業範疇三項目",
            hotel_scope3_menu,
            key=f"{industry}_scope3_selector"
        )

        if selected_hotel_scope3 == "員工通勤碳排放量":
            st.markdown("#### 員工通勤碳排放量")
            st.caption("請先選擇部門名稱並填寫人數，再選擇通勤方式、油品種類與公升數（或里程）進行碳排放計算。")

            hotel_departments = [
                "客務部",
                "房務部",
                "餐飲部",
                "業務與行銷部",
                "財務部",
                "人力資源部",
                "總務／工務／工程部",
                "其他部門",
            ]
            commute_modes = ["汽車", "機車", "大眾運輸", "混合式(如：機車+大眾運輸)"]
            fuel_options = ["92 無鉛汽油", "95 無鉛汽油", "98 無鉛汽油", "柴油", "無／不適用（大眾運輸／純電動）"]
            fuel_key_map = {
                "92 無鉛汽油": "gas92",
                "95 無鉛汽油": "gas95",
                "98 無鉛汽油": "gas98",
                "柴油": "diesel_mobile",
            }
            default_mode_factors = {
                "汽車": 0.1850,
                "機車": 0.0550,
                "大眾運輸": 0.0420,
                "混合式(如：機車+大眾運輸)": 0.0485,
            }

            c_dept1, c_dept2 = st.columns(2)
            with c_dept1:
                selected_dept = st.selectbox(
                    "部門名稱",
                    hotel_departments,
                    key=f"{industry}_scope3_commute_dept"
                )
            with c_dept2:
                emp_count = st.number_input(
                    "部門員工人數（人）",
                    min_value=0,
                    step=1,
                    key=f"{industry}_scope3_commute_emp_count"
                )

            commute_mode = st.selectbox(
                "通勤方式",
                commute_modes,
                key=f"{industry}_scope3_commute_mode"
            )

            hybrid_detail = ""
            if commute_mode == "混合式(如：機車+大眾運輸)":
                hybrid_detail = st.text_input(
                    "混合式通勤說明／比例（選填）",
                    placeholder="例如：機車接駁 3 公里 + 捷運／公車 10 公里，或各佔 50%",
                    key=f"{industry}_scope3_commute_hybrid_detail"
                )

            st.markdown("**油品與公升數計算設定**")
            c_fuel1, c_fuel2, c_fuel3 = st.columns(3)
            with c_fuel1:
                selected_fuel_type = st.selectbox(
                    "油品種類",
                    fuel_options,
                    key=f"{industry}_scope3_commute_fuel_type"
                )
            with c_fuel2:
                fuel_liters = st.number_input(
                    "油品公升數（L）",
                    min_value=0.0,
                    step=1.0,
                    help="可輸入該部門員工通勤估算或彙整之用油公升數（L）。",
                    key=f"{industry}_scope3_commute_liters"
                )
            with c_fuel3:
                default_fuel_ef = fuel_factor(fuel_key_map[selected_fuel_type]) if selected_fuel_type in fuel_key_map else 0.0
                fuel_ef = st.number_input(
                    "油品排放係數（kgCO₂e／L）",
                    min_value=0.0,
                    value=float(default_fuel_ef),
                    step=0.01,
                    format="%.6f",
                    key=f"{industry}_scope3_commute_fuel_ef"
                )

            calc_method = st.radio(
                "碳排放計算依據",
                ["依油品種類與公升數計算（L × 係數）", "依通勤里程計算（人-公里 × 係數）"],
                horizontal=True,
                key=f"{industry}_scope3_commute_calc_method"
            )

            total_person_km = 0.0
            commute_kg = 0.0
            used_activity = 0.0
            used_unit = ""
            used_ef = 0.0

            if calc_method == "依油品種類與公升數計算（L × 係數）":
                used_activity = float(fuel_liters)
                used_unit = "公升（L）"
                used_ef = float(fuel_ef)
                commute_kg = used_activity * used_ef
                if commute_kg > 0:
                    st.info(
                        f"部門：**{selected_dept}**（{int(emp_count)} 人）｜"
                        f"油品：{selected_fuel_type}（{used_activity:,.2f} L）"
                    )
            else:
                c_dist1, c_dist2, c_dist3 = st.columns(3)
                with c_dist1:
                    commute_days = st.number_input(
                        "盤查期間通勤天數（天）",
                        min_value=0.0,
                        value=240.0,
                        step=1.0,
                        key=f"{industry}_scope3_commute_days"
                    )
                with c_dist2:
                    daily_km = st.number_input(
                        "每人每日平均通勤里程（公里／天）",
                        min_value=0.0,
                        step=0.5,
                        help="可填寫每日往返總里程或單程里程。",
                        key=f"{industry}_scope3_commute_daily_km"
                    )
                with c_dist3:
                    commute_ef = st.number_input(
                        "通勤排放係數（kgCO₂e／人-公里）",
                        min_value=0.0,
                        value=default_mode_factors.get(commute_mode, 0.0550),
                        step=0.001,
                        format="%.4f",
                        key=f"{industry}_scope3_commute_ef"
                    )
                total_person_km = float(emp_count) * float(commute_days) * float(daily_km)
                used_activity = total_person_km
                used_unit = "人-公里"
                used_ef = float(commute_ef)
                commute_kg = used_activity * used_ef
                if total_person_km > 0:
                    st.info(
                        f"部門：**{selected_dept}**（{int(emp_count)} 人）｜"
                        f"累計通勤旅次里程：**{total_person_km:,.2f} 人-公里**｜"
                        f"油品註記：{selected_fuel_type}（{fuel_liters:,.2f} L）"
                    )

            commute_source = st.text_input(
                "排放係數來源／調查說明",
                placeholder="例如：環境部114年度車用汽油／柴油排放係數表或員工通勤問卷調查",
                key=f"{industry}_scope3_commute_source"
            )

            commute_ton = commute_kg / 1000.0
            if commute_kg > 0:
                st.success(f"員工通勤排放量估算：**{commute_kg:,.3f} kgCO₂e**（換算公噸：**{commute_ton:,.6f} tCO₂e**）")

            if st.button("儲存員工通勤碳排放資料", key=f"{industry}_save_scope3_commute"):
                if emp_count <= 0:
                    st.warning("請輸入大於 0 的部門員工人數。")
                elif used_activity <= 0 or used_ef <= 0:
                    st.warning("請輸入大於 0 的公升數（或通勤里程）與排放係數。")
                else:
                    default_ef_source = (
                        FUEL_PARAMETERS[fuel_key_map[selected_fuel_type]][6]
                        if calc_method == "依油品種類與公升數計算（L × 係數）" and selected_fuel_type in fuel_key_map
                        else f"員工通勤（{commute_mode}）排放係數"
                    )
                    source_text = commute_source.strip() or default_ef_source
                    if hybrid_detail.strip():
                        source_text = f"{source_text}；混合式說明：{hybrid_detail.strip()}"
                    add_record(
                        "範疇三間接排放",
                        f"員工通勤碳排放量－{selected_dept}（{commute_mode}）",
                        部門名稱=selected_dept,
                        員工人數=int(emp_count),
                        通勤方式=commute_mode,
                        油品種類=selected_fuel_type,
                        油品公升數_L=float(fuel_liters),
                        計算依據=calc_method,
                        使用量=float(used_activity),
                        單位=used_unit,
                        排放係數_kgCO2e_每單位=float(used_ef),
                        估算排放量_kgCO2e=float(commute_kg),
                        估算排放量_tCO2e=float(commute_ton),
                        排放係數來源=source_text,
                    )
                    st.success(f"{selected_dept}員工通勤碳排放資料已儲存！")

        elif selected_hotel_scope3 == "上游購買的資本物品產生排放量":
            st.markdown("#### 上游購買的資本物品產生排放量")
            st.caption("例如：毛巾、浴巾、枕頭、床單被套等客房相關備品或資本物品。公式：購買數量 × 產品碳足跡（kgCO₂e／單位）。")
            c_cap1, c_cap2 = st.columns(2)
            with c_cap1:
                cap_item_type = st.selectbox(
                    "備品／資本物品類別",
                    ["毛巾／浴巾類", "枕頭／寢具類", "客房一次性備品", "其他客房／營運資本物品"],
                    key=f"{industry}_scope3_cap_type"
                )
                cap_item_name = st.text_input(
                    "具體品項名稱",
                    value="毛巾、枕頭類相關備品",
                    key=f"{industry}_scope3_cap_name"
                )
                cap_qty = st.number_input(
                    "購買數量",
                    min_value=0.0,
                    step=10.0,
                    key=f"{industry}_scope3_cap_qty"
                )
            with c_cap2:
                cap_unit = st.selectbox(
                    "數量單位",
                    ["條", "顆", "組", "件", "箱", "公斤（kg）"],
                    key=f"{industry}_scope3_cap_unit"
                )
                cap_cf = st.number_input(
                    "排放係數／產品碳足跡（kgCO₂e／單位）",
                    min_value=0.0,
                    step=0.01,
                    format="%.4f",
                    key=f"{industry}_scope3_cap_cf"
                )
                cap_source = st.text_input(
                    "係數來源／供應商資料",
                    placeholder="例如：供應商提供之產品碳足跡資料／環境部碳足跡資料庫",
                    key=f"{industry}_scope3_cap_source"
                )

            cap_kg = cap_qty * cap_cf
            cap_ton = cap_kg / 1000.0
            if cap_kg > 0:
                st.success(f"上游購買資本物品排放量估算：**{cap_kg:,.3f} kgCO₂e**（換算公噸：**{cap_ton:,.6f} tCO₂e**）")

            if st.button("儲存上游購買的資本物品資料", key=f"{industry}_save_scope3_cap"):
                if cap_qty <= 0 or cap_cf <= 0:
                    st.warning("請輸入大於 0 的購買數量與排放係數。")
                else:
                    label_name = cap_item_name.strip() or cap_item_type
                    add_record(
                        "範疇三間接排放",
                        f"上游購買的資本物品－{label_name}",
                        物品類別=cap_item_type,
                        使用量=float(cap_qty),
                        單位=cap_unit,
                        產品排放係數_kgCO2e_每單位=float(cap_cf),
                        排放係數_kgCO2e_每單位=float(cap_cf),
                        估算排放量_kgCO2e=float(cap_kg),
                        估算排放量_tCO2e=float(cap_ton),
                        排放係數來源=cap_source.strip() or "向廠商索取備品／資本物品碳足跡資料",
                    )
                    st.success("上游購買的資本物品資料已儲存！")

        elif selected_hotel_scope3 == "銷售產品加工產生的排放量":
            st.markdown("#### 銷售產品加工產生的排放量")
            st.caption("例如：飯店自有品牌之洗髮精、沐浴乳、護膚乳液等洗護產品加工製造排放。公式：產品數量 × 加工排放係數（kgCO₂e／單位）。")
            c_proc1, c_proc2 = st.columns(2)
            with c_proc1:
                proc_category = st.selectbox(
                    "自有品牌產品類別",
                    ["自有品牌洗髮精／沐浴乳", "自有品牌護膚／保養洗護產品", "自有品牌香氛／清潔用品", "其他自有品牌銷售產品"],
                    key=f"{industry}_scope3_proc_cat"
                )
                proc_name = st.text_input(
                    "產品名稱",
                    value="自有品牌洗護產品",
                    key=f"{industry}_scope3_proc_name"
                )
                proc_qty = st.number_input(
                    "銷售／加工產品數量",
                    min_value=0.0,
                    step=10.0,
                    key=f"{industry}_scope3_proc_qty"
                )
            with c_proc2:
                proc_unit = st.selectbox(
                    "數量單位",
                    ["瓶", "罐", "組", "件", "公升（L）", "公斤（kg）"],
                    key=f"{industry}_scope3_proc_unit"
                )
                proc_cf = st.number_input(
                    "加工排放係數（kgCO₂e／單位）",
                    min_value=0.0,
                    step=0.01,
                    format="%.4f",
                    key=f"{industry}_scope3_proc_cf"
                )
                proc_source = st.text_input(
                    "係數來源／代工廠資料",
                    placeholder="例如：代工廠製程能耗推估／產品碳足跡資料",
                    key=f"{industry}_scope3_proc_source"
                )

            proc_kg = proc_qty * proc_cf
            proc_ton = proc_kg / 1000.0
            if proc_kg > 0:
                st.success(f"銷售產品加工排放量估算：**{proc_kg:,.3f} kgCO₂e**（換算公噸：**{proc_ton:,.6f} tCO₂e**）")

            if st.button("儲存銷售產品加工資料", key=f"{industry}_save_scope3_proc"):
                if proc_qty <= 0 or proc_cf <= 0:
                    st.warning("請輸入大於 0 的產品數量與加工排放係數。")
                else:
                    label_name = proc_name.strip() or proc_category
                    add_record(
                        "範疇三間接排放",
                        f"銷售產品加工－{label_name}",
                        產品類別=proc_category,
                        使用量=float(proc_qty),
                        單位=proc_unit,
                        產品排放係數_kgCO2e_每單位=float(proc_cf),
                        排放係數_kgCO2e_每單位=float(proc_cf),
                        估算排放量_kgCO2e=float(proc_kg),
                        估算排放量_tCO2e=float(proc_ton),
                        排放係數來源=proc_source.strip() or "自有品牌產品加工排放係數資料",
                    )
                    st.success("銷售產品加工資料已儲存！")

        elif selected_hotel_scope3 == "營運廢棄物處理":
            st.markdown("#### 營運廢棄物處理碳排放量")
            st.caption("已內建環境部《溫室氣體排放係數管理表》（化糞池／汙水處理）與《產品碳足跡資訊網》（一般廢棄物焚化／掩埋／回收等）公告係數，選擇類型與單位後將自動帶入。")

            waste_types = list(WASTE_TREATMENT_FACTORS.keys())
            init_waste_type = st.session_state.get(f"{industry}_scope3_waste_type", waste_types[0])
            init_waste_info = WASTE_TREATMENT_FACTORS[init_waste_type]
            init_waste_unit = st.session_state.get(f"{industry}_scope3_waste_unit", init_waste_info["default_unit"])
            if init_waste_unit not in init_waste_info["units"]:
                init_waste_unit = init_waste_info["default_unit"]
            init_waste_ef = float(init_waste_info["units"][init_waste_unit])

            def on_waste_type_change():
                w_type = st.session_state.get(f"{industry}_scope3_waste_type", waste_types[0])
                info = WASTE_TREATMENT_FACTORS[w_type]
                def_unit = info["default_unit"]
                st.session_state[f"{industry}_scope3_waste_unit"] = def_unit
                st.session_state[f"{industry}_scope3_waste_ef"] = float(info["units"][def_unit])
                st.session_state[f"{industry}_scope3_waste_source"] = info["source"]

            def on_waste_unit_change():
                w_type = st.session_state.get(f"{industry}_scope3_waste_type", waste_types[0])
                w_unit = st.session_state.get(f"{industry}_scope3_waste_unit")
                info = WASTE_TREATMENT_FACTORS[w_type]
                if w_unit in info["units"]:
                    st.session_state[f"{industry}_scope3_waste_ef"] = float(info["units"][w_unit])

            c_wst1, c_wst2 = st.columns(2)
            with c_wst1:
                waste_type = st.selectbox(
                    "營運廢棄物／汙水處理類型",
                    waste_types,
                    on_change=on_waste_type_change,
                    key=f"{industry}_scope3_waste_type"
                )
                current_waste_info = WASTE_TREATMENT_FACTORS[waste_type]
                available_units = list(current_waste_info["units"].keys())

                # 若為化糞池，額外提供「人數 × 時數」輔助換算器，方便直接算出人-小時
                if waste_type == "化糞池（生活污水／污泥處理）":
                    c_sep1, c_sep2 = st.columns(2)
                    with c_sep1:
                        sep_people = st.number_input(
                            "估算使用人數（人，選填輔助換算）",
                            min_value=0,
                            step=1,
                            key=f"{industry}_scope3_septic_people"
                        )
                    with c_sep2:
                        sep_hours = st.number_input(
                            "每人停留／工時（小時，如員工年工時2400）",
                            min_value=0.0,
                            value=2400.0,
                            step=10.0,
                            key=f"{industry}_scope3_septic_hours"
                        )
                    if sep_people > 0 and sep_hours > 0:
                        st.caption(f"💡 輔助換算結果：{sep_people} 人 × {sep_hours:,.1f} 小時 = **{sep_people * sep_hours:,.1f} 人-小時**（可直接填入下方處理量）")

                waste_amount = st.number_input(
                    "廢棄物／汙水處理量",
                    min_value=0.0,
                    step=10.0,
                    key=f"{industry}_scope3_waste_amount"
                )
            with c_wst2:
                waste_unit = st.selectbox(
                    "處理量單位（切換單位自動換算係數）",
                    available_units,
                    on_change=on_waste_unit_change,
                    key=f"{industry}_scope3_waste_unit"
                )
                waste_ef = st.number_input(
                    "排放係數（kgCO₂e／單位，已自動帶入環境部公告值）",
                    min_value=0.0,
                    value=init_waste_ef,
                    step=0.0001,
                    format="%.6f",
                    key=f"{industry}_scope3_waste_ef"
                )
            waste_source = st.text_input(
                "係數來源（已自動帶入環境部公告出處）",
                value=st.session_state.get(f"{industry}_scope3_waste_source", current_waste_info["source"]),
                key=f"{industry}_scope3_waste_source"
            )

            st.caption(f"📌 目前選用係數依據：{current_waste_info['source']}")

            waste_kg = waste_amount * waste_ef
            waste_ton = waste_kg / 1000.0
            if waste_kg > 0:
                st.success(f"營運廢棄物／汙水處理排放量估算：**{waste_kg:,.3f} kgCO₂e**（換算公噸：**{waste_ton:,.6f} tCO₂e**）")

            if st.button("儲存營運廢棄物處理資料", key=f"{industry}_save_scope3_waste"):
                if waste_amount <= 0 or waste_ef <= 0:
                    st.warning("請輸入大於 0 的處理量與排放係數。")
                else:
                    add_record(
                        "範疇三間接排放",
                        f"營運廢棄物處理－{waste_type}",
                        廢棄物處理類型=waste_type,
                        使用量=float(waste_amount),
                        單位=waste_unit,
                        排放係數_kgCO2e_每單位=float(waste_ef),
                        估算排放量_kgCO2e=float(waste_kg),
                        估算排放量_tCO2e=float(waste_ton),
                        排放係數來源=waste_source.strip() or current_waste_info["source"],
                    )
                    st.success("營運廢棄物處理資料已儲存！")

    # ------------------------------------------------------
    # 便利商店專屬：範疇三間接排放計算（下拉式選單選擇後顯示）
    # ------------------------------------------------------
    if industry == "便利商店":
        st.divider()
        st.markdown('<div class="section-title">便利商店專屬－範疇三間接排放計算</div>', unsafe_allow_html=True)
        st.caption("針對便利商店營運特性，計算進貨紙杯／包材耗材、電力上游與輸配電損失、新購入之設備，以及運輸碳排放等範疇三間接排放量。")
        convenience_scope3_menu = [
            "請選擇範疇三計算項目...",
            "進貨紙杯／商品包材與耗材",
            "電力上游排放與輸配電損失",
            "新購入之設備",
            "運輸碳排放計算",
        ]
        selected_scope3 = st.selectbox(
            "選擇便利商店範疇三項目",
            convenience_scope3_menu,
            key=f"{industry}_scope3_selector"
        )

        if selected_scope3 == "進貨紙杯／商品包材與耗材":
            st.markdown("#### 進貨紙杯／商品包材與耗材碳排放量計算")
            st.caption("公式：產品碳足跡 × 商品數量（自動換算公噸 tCO₂e）。")
            c_s3_1, c_s3_2 = st.columns(2)
            with c_s3_1:
                pkg_item_name = st.text_input(
                    "進貨項目名稱",
                    value="進貨紙杯／商品包材與耗材",
                    key=f"{industry}_scope3_pkg_name"
                )
                pkg_qty = st.number_input(
                    "商品數量（個／杯／件）",
                    min_value=0.0,
                    step=100.0,
                    key=f"{industry}_scope3_pkg_qty"
                )
            with c_s3_2:
                pkg_unit = st.selectbox(
                    "數量單位",
                    ["個", "杯", "包", "箱", "件"],
                    key=f"{industry}_scope3_pkg_unit"
                )
                pkg_cf = st.number_input(
                    "廠商提供產品碳足跡（kgCO₂e／單位）",
                    min_value=0.0,
                    step=0.001,
                    format="%.4f",
                    key=f"{industry}_scope3_pkg_cf"
                )
            pkg_source = st.text_input(
                "碳足跡資料來源／供應商名稱",
                placeholder="例如：供應商提供之產品碳足跡聲明書",
                key=f"{industry}_scope3_pkg_source"
            )

            pkg_kg = pkg_qty * pkg_cf
            pkg_ton = pkg_kg / 1000.0
            if pkg_kg > 0:
                st.success(f"進貨紙杯／包材耗材排放量估算：**{pkg_kg:,.3f} kgCO₂e**（換算公噸：**{pkg_ton:,.6f} tCO₂e**）")

            if st.button("儲存進貨紙杯／包材耗材資料", key=f"{industry}_save_scope3_pkg"):
                if pkg_qty <= 0 or pkg_cf <= 0:
                    st.warning("請輸入大於 0 的商品數量與產品碳足跡。")
                else:
                    add_record(
                        "範疇三間接排放",
                        pkg_item_name.strip() or "進貨紙杯／商品包材與耗材",
                        使用量=float(pkg_qty),
                        單位=pkg_unit,
                        產品排放係數_kgCO2e_每單位=float(pkg_cf),
                        排放係數_kgCO2e_每單位=float(pkg_cf),
                        估算排放量_kgCO2e=float(pkg_kg),
                        估算排放量_tCO2e=float(pkg_ton),
                        排放係數來源=pkg_source.strip() or "向廠商索取產品碳足跡資料",
                    )
                    st.success("進貨紙杯／包材耗材資料已儲存！")

        elif selected_scope3 == "電力上游排放與輸配電損失":
            st.markdown("#### 電力上游排放與輸配電損失計算")
            st.caption("電力上游排放 = 年度用電量(kWh) × 電力上游排放係數；輸配電損失 = 年度用電量 × 輸配電損失率 × 電力排放係數；合計 = 電力上游排放 + 輸配電損失。")

            default_scope3_year = int(st.session_state.get(f"{industry}_scope3_el_year", date.today().year))
            eligible_ef_years = [y for y in ELECTRICITY_FACTORS if y <= default_scope3_year]
            init_ef = float(ELECTRICITY_FACTORS[max(eligible_ef_years)][0]) if eligible_ef_years else 0.466
            eligible_loss_years = [y for y in TAIPOWER_LINE_LOSS_RATES if y <= default_scope3_year]
            init_loss_rate = float(TAIPOWER_LINE_LOSS_RATES[max(eligible_loss_years)][0]) if eligible_loss_years else 3.19

            def sync_taipower_scope3_defaults():
                """當切換資料年度時，同步更新電力排放係數與台電輸配電損失率預設值。"""
                yr = int(st.session_state.get(f"{industry}_scope3_el_year", default_scope3_year))
                ef_candidates = [y for y in ELECTRICITY_FACTORS if y <= yr]
                if ef_candidates:
                    st.session_state[f"{industry}_scope3_el_ef"] = float(ELECTRICITY_FACTORS[max(ef_candidates)][0])
                loss_candidates = [y for y in TAIPOWER_LINE_LOSS_RATES if y <= yr]
                if loss_candidates:
                    st.session_state[f"{industry}_scope3_el_loss_rate"] = float(TAIPOWER_LINE_LOSS_RATES[max(loss_candidates)][0])

            c_el1, c_el2 = st.columns(2)
            with c_el1:
                el_year = st.number_input(
                    "資料年度（切換年度將自動代入台電線損率）",
                    min_value=2000,
                    max_value=2100,
                    value=default_scope3_year,
                    on_change=sync_taipower_scope3_defaults,
                    key=f"{industry}_scope3_el_year"
                )
                # 自動帶入已填寫的電費帳單用電量作為預設參考值
                default_kwh = float(st.session_state.get(f"{industry}_electricity_amount", 0.0))
                annual_kwh = st.number_input(
                    "年度用電量（kWh）",
                    min_value=0.0,
                    value=default_kwh,
                    step=100.0,
                    key=f"{industry}_scope3_el_kwh"
                )
            with c_el2:
                el_factor = st.number_input(
                    "電力排放係數（kgCO₂e/kWh）",
                    min_value=0.0,
                    value=init_ef,
                    step=0.001,
                    format="%.4f",
                    key=f"{industry}_scope3_el_ef"
                )
                upstream_factor = st.number_input(
                    "電力上游排放係數（kgCO₂e/kWh）",
                    min_value=0.0,
                    value=0.0880,
                    step=0.001,
                    format="%.4f",
                    help="請依環境部氣候變遷署公告之電力碳足跡減去電力排碳係數填寫。",
                    key=f"{industry}_scope3_el_upstream_ef"
                )

            loss_rate_pct = st.number_input(
                "輸配電損失率（%，已自動帶入台電公告值）",
                min_value=0.0,
                max_value=100.0,
                value=init_loss_rate,
                step=0.01,
                format="%.2f",
                help="預設值取自台電官網「近五年線路損失率變化情形」：2021年 3.82%、2022年 3.53%、2023年 3.20%、2024年 2.93%、2025年 3.19%。",
                key=f"{industry}_scope3_el_loss_rate"
            )
            st.caption("📌 台電官方近五年全系統線路損失率參考：2021年 **3.82%** ｜ 2022年 **3.53%** ｜ 2023年 **3.20%** ｜ 2024年 **2.93%** ｜ 2025年 **3.19%**（資料來源：台灣電力公司）")
            loss_rate = loss_rate_pct / 100.0

            upstream_emission = annual_kwh * upstream_factor
            td_loss_emission = annual_kwh * loss_rate * el_factor
            total_scope3_el = upstream_emission + td_loss_emission
            combined_ef = upstream_factor + (loss_rate * el_factor)

            if annual_kwh > 0:
                m1, m2, m3 = st.columns(3)
                m1.metric("電力上游排放", f"{upstream_emission:,.3f} kgCO₂e")
                m2.metric("輸配電損失排放", f"{td_loss_emission:,.3f} kgCO₂e")
                m3.metric("範疇三電力合計", f"{total_scope3_el:,.3f} kgCO₂e")
                st.caption(f"換算公噸合計：**{total_scope3_el / 1000.0:,.6f} tCO₂e**")

            if st.button("儲存電力上游與輸配電損失資料", key=f"{industry}_save_scope3_el"):
                if annual_kwh <= 0:
                    st.warning("請輸入大於 0 的年度用電量（kWh）。")
                else:
                    matched_loss_years = [yr for yr in TAIPOWER_LINE_LOSS_RATES if yr <= int(el_year)]
                    loss_source_note = (
                        TAIPOWER_LINE_LOSS_RATES[max(matched_loss_years)][1]
                        if matched_loss_years else "台電公告線路損失率"
                    )
                    add_record(
                        "範疇三間接排放",
                        "電力上游排放與輸配電損失",
                        年度=int(el_year),
                        資料期間=f"{int(el_year)}年度",
                        使用量=float(annual_kwh),
                        單位="度（kWh）",
                        電力排放係數_kgCO2e_kWh=float(el_factor),
                        電力上游排放係數_kgCO2e_kWh=float(upstream_factor),
                        輸配電損失率_百分比=float(loss_rate_pct),
                        電力上游排放_kgCO2e=float(upstream_emission),
                        輸配電損失排放_kgCO2e=float(td_loss_emission),
                        排放係數_kgCO2e_每單位=float(combined_ef),
                        估算排放量_kgCO2e=float(total_scope3_el),
                        估算排放量_tCO2e=float(total_scope3_el / 1000.0),
                        排放係數來源=f"上游係數 {upstream_factor:.4f} + 輸配電損失率 {loss_rate_pct:.2f}%（{loss_source_note}）× 電力係數 {el_factor:.4f}",
                    )
                    st.success("電力上游排放與輸配電損失資料已儲存！")

        elif selected_scope3 == "新購入之設備":
            st.markdown("#### 新購入之設備碳排放量計算")
            st.caption("資料來源：向廠商索取設備產品碳足跡資料與新購入設備數量。公式：碳足跡 × 商品數量（同步換算公噸 tCO₂e）。")
            c_eq1, c_eq2 = st.columns(2)
            with c_eq1:
                new_eq_name = st.text_input(
                    "新購入設備名稱",
                    value="新購入之設備",
                    key=f"{industry}_scope3_new_eq_name"
                )
                new_eq_qty = st.number_input(
                    "商品數量（台／件）",
                    min_value=0.0,
                    step=1.0,
                    key=f"{industry}_scope3_new_eq_qty"
                )
            with c_eq2:
                new_eq_unit = st.selectbox(
                    "數量單位",
                    ["台", "件", "組", "個"],
                    key=f"{industry}_scope3_new_eq_unit"
                )
                new_eq_cf = st.number_input(
                    "廠商提供碳足跡（kgCO₂e／單位）",
                    min_value=0.0,
                    step=0.1,
                    format="%.4f",
                    key=f"{industry}_scope3_new_eq_cf"
                )
            new_eq_source = st.text_input(
                "碳足跡資料來源／供應商名稱",
                placeholder="例如：設備供應商提供之產品碳足跡聲明／盤查報告",
                key=f"{industry}_scope3_new_eq_source"
            )

            new_eq_kg = new_eq_qty * new_eq_cf
            new_eq_ton = new_eq_kg / 1000.0
            if new_eq_kg > 0:
                st.success(f"新購入之設備排放量估算：**{new_eq_kg:,.3f} kgCO₂e**（換算公噸：**{new_eq_ton:,.6f} tCO₂e**）")

            if st.button("儲存新購入之設備資料", key=f"{industry}_save_scope3_new_eq"):
                if new_eq_qty <= 0 or new_eq_cf <= 0:
                    st.warning("請輸入大於 0 的商品數量與碳足跡。")
                else:
                    add_record(
                        "範疇三間接排放",
                        new_eq_name.strip() or "新購入之設備",
                        使用量=float(new_eq_qty),
                        單位=new_eq_unit,
                        產品排放係數_kgCO2e_每單位=float(new_eq_cf),
                        排放係數_kgCO2e_每單位=float(new_eq_cf),
                        估算排放量_kgCO2e=float(new_eq_kg),
                        估算排放量_tCO2e=float(new_eq_ton),
                        排放係數來源=new_eq_source.strip() or "向廠商索取設備碳足跡資料",
                    )
                    st.success("新購入之設備資料已儲存！")

        elif selected_scope3 == "運輸碳排放計算":
            st.markdown("#### 運輸碳排放計算")
            st.caption("資料來源：讀取 `data/資料庫.xlsx` 之「運輸排放係數」工作表，由下拉式選單選取「碳排放係數名稱」後自動帶入對應排放係數進行計算。")

            transport_db, load_err = load_transport_factors_from_excel("data/資料庫.xlsx", "運輸排放係數")
            if load_err:
                st.info(f"ℹ️ {load_err}（已載入內建運輸排放係數名稱與對應數值，您仍可於下拉選單或數值框調整）")

            # 合併預設係數對應表與 Excel 讀取到的係數
            combined_transport_map = dict(DEFAULT_TRANSPORT_FACTOR_MAP)
            for name_key, info in transport_db.items():
                if info.get("factor", 0.0) > 0:
                    combined_transport_map[name_key] = float(info["factor"])
                elif name_key not in combined_transport_map:
                    combined_transport_map[name_key] = 0.0

            preset_transport_names = [
                "低地板甲類市區公車運輸服務(包含營業據點及公車站點排放)",
                "乙類市區公車運輸服務(包含營業據點及公車站點排放)",
                "普通甲類市區公車運輸服務(包含營業據點及公車站點排放)",
                "營業大客車(市區公車及公路客運-柴油)",
                "自用大客車(柴油)",
                "自用小客車(汽油)",
                "營業小客車(汽油)",
                "機器腳踏車(汽油)",
                "航空旅客運輸服務(松山-金門)",
                "臺灣鐵路運輸服務(柴聯車)",
                "臺灣鐵路運輸服務(電聯車)",
                "高速鐵路運輸服務",
                "營業大貨車(柴油)",
                "營業小貨車(柴油)",
                "營業小貨車(汽油)",
                "自用大貨車(柴油)",
                "自用小貨車(汽油)",
                "自用小貨車(柴油)",
                "營業小貨車(汽油)",
                "營業小貨車(柴油)",
                "營業大貨車(柴油)",
            ]
            merged_transport_names = list(dict.fromkeys(preset_transport_names + list(combined_transport_map.keys())))

            placeholder_option = "請選擇碳排放係數名稱..."
            transport_dropdown_options = [placeholder_option] + merged_transport_names

            # 建立排放係數下拉選單選項（含科學記號與小數顯示，並支援自訂輸入）
            factor_choice_labels = []
            factor_label_to_val = {}
            for name_item in merged_transport_names:
                val = float(combined_transport_map.get(name_item, 0.0))
                lbl = f"{val:.3E} kgCO₂e（{name_item}）"
                if lbl not in factor_label_to_val:
                    factor_choice_labels.append(lbl)
                    factor_label_to_val[lbl] = val
            custom_ef_option = "自訂輸入排放係數"
            ef_dropdown_options = factor_choice_labels + [custom_ef_option]

            def on_transport_name_change():
                chosen = st.session_state.get(f"{industry}_scope3_transport_name")
                if chosen in combined_transport_map:
                    ef_val = float(combined_transport_map[chosen])
                    st.session_state[f"{industry}_scope3_transport_ef"] = ef_val
                    matched_lbl = f"{ef_val:.3E} kgCO₂e（{chosen}）"
                    if matched_lbl in factor_label_to_val:
                        st.session_state[f"{industry}_scope3_transport_ef_select"] = matched_lbl
                    else:
                        st.session_state[f"{industry}_scope3_transport_ef_select"] = custom_ef_option
                if chosen in transport_db and transport_db[chosen].get("unit"):
                    st.session_state[f"{industry}_scope3_transport_unit"] = transport_db[chosen]["unit"]

            def on_transport_ef_select_change():
                selected_lbl = st.session_state.get(f"{industry}_scope3_transport_ef_select")
                if selected_lbl in factor_label_to_val:
                    st.session_state[f"{industry}_scope3_transport_ef"] = float(factor_label_to_val[selected_lbl])

            c_tr1, c_tr2 = st.columns(2)
            with c_tr1:
                selected_transport_name = st.selectbox(
                    "碳排放係數名稱",
                    transport_dropdown_options,
                    on_change=on_transport_name_change,
                    key=f"{industry}_scope3_transport_name"
                )
                c_tr_sub1, c_tr_sub2 = st.columns(2)
                with c_tr_sub1:
                    cargo_ton = st.number_input(
                        "貨物重量（公噸，選填輔助換算）",
                        min_value=0.0,
                        step=0.1,
                        key=f"{industry}_scope3_transport_ton"
                    )
                with c_tr_sub2:
                    transport_km = st.number_input(
                        "運輸距離（公里，選填輔助換算）",
                        min_value=0.0,
                        step=1.0,
                        key=f"{industry}_scope3_transport_km"
                    )
                if cargo_ton > 0 and transport_km > 0:
                    st.caption(f"💡 延噸公里輔助換算：{cargo_ton:,.3f} 公噸 × {transport_km:,.2f} 公里 = **{cargo_ton * transport_km:,.3f} t-km**（可填入下方運輸活動量）")

                transport_activity = st.number_input(
                    "運輸活動量（如延噸公里 t-km 或延車公里 v-km）",
                    min_value=0.0,
                    step=10.0,
                    key=f"{industry}_scope3_transport_activity"
                )
            with c_tr2:
                transport_unit = st.text_input(
                    "活動量單位",
                    value=st.session_state.get(f"{industry}_scope3_transport_unit", "延噸公里（t-km）"),
                    key=f"{industry}_scope3_transport_unit"
                )
                st.selectbox(
                    "排放係數選擇（依所選項目自動帶入）",
                    ef_dropdown_options,
                    on_change=on_transport_ef_select_change,
                    key=f"{industry}_scope3_transport_ef_select"
                )
                default_ef_val = float(combined_transport_map.get(selected_transport_name, 0.0)) if selected_transport_name in combined_transport_map else 0.0
                transport_ef = st.number_input(
                    "排放係數數值（kgCO₂e／單位）",
                    min_value=0.0,
                    value=float(st.session_state.get(f"{industry}_scope3_transport_ef", default_ef_val)),
                    step=0.0001,
                    format="%.6f",
                    key=f"{industry}_scope3_transport_ef"
                )
                st.caption(f"目前選用排放係數：**{transport_ef:.3E} kgCO₂e**（{transport_ef:.6f}）")

            transport_kg = transport_activity * transport_ef
            transport_ton_co2e = transport_kg / 1000.0
            if transport_kg > 0:
                st.success(f"運輸碳排放量估算：**{transport_kg:,.3f} kgCO₂e**（換算公噸：**{transport_ton_co2e:,.6f} tCO₂e**）")

            if st.button("儲存運輸碳排放資料", key=f"{industry}_save_scope3_transport"):
                if selected_transport_name == placeholder_option and transport_db:
                    st.warning("請先從下拉式選單選擇碳排放係數名稱。")
                elif transport_activity <= 0 or transport_ef <= 0:
                    st.warning("請輸入大於 0 的運輸活動量與排放係數。")
                else:
                    chosen_label = (
                        "自訂運輸排放係數"
                        if selected_transport_name == placeholder_option
                        else selected_transport_name
                    )
                    add_record(
                        "範疇三間接排放",
                        f"運輸碳排放－{chosen_label}",
                        碳排放係數名稱=chosen_label,
                        使用量=float(transport_activity),
                        單位=transport_unit.strip() or "延噸公里（t-km）",
                        排放係數_kgCO2e_每單位=float(transport_ef),
                        估算排放量_kgCO2e=float(transport_kg),
                        估算排放量_tCO2e=float(transport_ton_co2e),
                    )
                    st.success("運輸碳排放資料已儲存！")

    # ------------------------------------------------------
    # 七、活動資料照片
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">七、活動資料照片</div>', unsafe_allow_html=True)
    st.caption("可上傳設備照片、能源帳單、消防設備或其他活動佐證照片。支援 JPG、JPEG、PNG 格式。")
    uploads = st.file_uploader("選擇要上傳的照片", type=["jpg", "jpeg", "png"], accept_multiple_files=True, key="activity_photo_uploader")
    if uploads:
        added = 0
        for uploaded in uploads:
            data = uploaded.getvalue()
            digest = hashlib.md5(data).hexdigest()
            if digest not in st.session_state.uploaded_photos:
                st.session_state.uploaded_photos[digest] = {"name": uploaded.name, "data": data, "type": uploaded.type}
                added += 1
        if added:
            st.success(f"成功新增 {added} 張照片！")
    if st.session_state.uploaded_photos:
        st.markdown("#### 已上傳照片")
        photos = list(st.session_state.uploaded_photos.values())
        for offset in range(0, len(photos), 3):
            cols = st.columns(3)
            for col, photo in zip(cols, photos[offset:offset + 3]):
                with col:
                    st.image(photo["data"], caption=photo["name"], use_container_width=True)
        st.download_button("📦 下載全部照片（ZIP）", make_photo_zip(), "ESG_活動照片.zip", "application/zip", use_container_width=True)
    else:
        st.info("目前尚未上傳照片。")

    # ------------------------------------------------------
    # 八、溫室氣體排放量統計
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">八、溫室氣體排放量統計</div>', unsafe_allow_html=True)
    st.caption("以下統計以已儲存資料為準。範疇一、範疇二及範疇三分開累計，車輛基本資料不會直接換算排放量。")
    emissions = emission_dataframe(st.session_state.records)
    if not emissions.empty:
        e1 = emissions[emissions["排放範疇"] == "範疇一－直接排放"].copy()
        e2 = emissions[emissions["排放範疇"] == "範疇二－能源間接排放"].copy()
        e3 = emissions[emissions["排放範疇"] == "範疇三－其他間接排放"].copy()
        total1 = e1["排放量（kgCO₂e）"].sum()
        total2 = e2["排放量（kgCO₂e）"].sum()
        total3 = e3["排放量（kgCO₂e）"].sum()
        total = total1 + total2 + total3
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("範疇一－直接排放", f"{total1:,.2f} kgCO₂e")
        c2.metric("範疇二－能源間接排放", f"{total2:,.2f} kgCO₂e")
        c3.metric("範疇三－其他間接排放", f"{total3:,.2f} kgCO₂e")
        c4.metric("排放量合計", f"{total:,.2f} kgCO₂e")

        st.markdown("### 📊 排放圖表儀表板")
        dash_left, dash_right = st.columns(2)

        with dash_left:
            st.markdown("#### 範疇一／範疇二／範疇三排放比較")
            scope_rows = emissions.copy()
            scope_rows["圖表範疇"] = scope_rows["排放範疇"].replace({
                "範疇一－直接排放": "範疇一－直接排放",
                "範疇二－能源間接排放": "範疇二－能源間接排放",
                "範疇三－其他間接排放": "範疇三－其他間接排放",
            })
            scope_chart = dashboard_split(scope_rows, "圖表範疇")
            st.bar_chart(scope_chart, use_container_width=True,
                         color=["#6E8B73", "#E69A55"], stack=False)
            if total > 0:
                st.caption(
                    f"範疇一占比：{total1 / total * 100:.2f}%　｜　"
                    f"範疇二占比：{total2 / total * 100:.2f}%　｜　"
                    f"範疇三占比：{total3 / total * 100:.2f}%"
                )

        with dash_right:
            st.markdown("#### 排放來源排行（前 10 名）")
            source_totals = emissions.groupby("排放源")["排放量（kgCO₂e）"].sum()
            top_sources = source_totals.sort_values(ascending=False).head(10).index
            source_chart = dashboard_split(
                emissions[emissions["排放源"].isin(top_sources)], "排放源"
            )
            st.bar_chart(source_chart, use_container_width=True,
                         color=["#6E8B73", "#E69A55"], stack=False)

        st.markdown("#### 排放類別組成")
        category_chart = dashboard_split(emissions, "排放類別")
        st.bar_chart(category_chart, use_container_width=True,
                     color=["#6E8B73", "#E69A55"], stack=False)
        st.caption("綠色代表匯入的原始資料；橘色代表修改或新增的資料。圖表依目前已儲存且可計算的活動數據自動更新。")

        st.markdown("### 範疇一－直接排放明細")
        if not e1.empty:
            st.dataframe(e1, use_container_width=True, hide_index=True)
            st.metric("範疇一換算公噸", f"{total1 / 1000:,.6f} tCO₂e")
        else:
            st.info("目前沒有範疇一排放量資料。")
        st.divider()
        st.markdown("### 範疇二－能源間接排放明細")
        if not e2.empty:
            st.dataframe(e2, use_container_width=True, hide_index=True)
            st.metric("範疇二換算公噸", f"{total2 / 1000:,.6f} tCO₂e")
        else:
            st.info("目前沒有範疇二排放量資料。")
        if not e3.empty or industry in ["便利商店", "旅館業"]:
            st.divider()
            st.markdown("### 範疇三－其他間接排放明細")
            if not e3.empty:
                st.dataframe(e3, use_container_width=True, hide_index=True)
                st.metric("範疇三換算公噸", f"{total3 / 1000:,.6f} tCO₂e")
            else:
                st.info("目前沒有範疇三排放量資料。")
        st.divider()
        st.markdown("### 各排放源累計統計")
        by_source = emissions.groupby(["排放範疇", "排放源"], as_index=False)["排放量（kgCO₂e）"].sum()
        by_source = by_source.sort_values("排放量（kgCO₂e）", ascending=False)
        by_source["排放占比（%）"] = by_source["排放量（kgCO₂e）"] / total * 100 if total else 0
        st.dataframe(
            by_source, use_container_width=True, hide_index=True,
            column_config={
                "排放量（kgCO₂e）": st.column_config.NumberColumn(format="%.3f"),
                "排放占比（%）": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )
        st.download_button(
            "📥 下載範疇一、範疇二及範疇三排放明細 CSV",
            emissions.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig"),
            "ESG_範疇一至範疇三排放明細.csv", "text/csv", use_container_width=True,
        )
    else:
        st.info("目前尚無已儲存且可計算的排放數據。")

    if unknown_refrigerants:
        st.warning("以下冷媒目前沒有已核對的 GWP100 值：" + "、".join(sorted(set(unknown_refrigerants))))

    st.markdown("#### 排放係數與計算範圍說明")
    st.caption("電力依資料年度選用係數：2024年0.474、2025年0.466 kgCO₂e/kWh。燃料熱值採環境部114年度公告值；天然氣可選NG1或NG2。燃料燃燒依低位熱值及CO₂、CH₄、N₂O排放係數計算，CH₄／N₂O GWP採IPCC AR5。冷媒採IPCC AR6 GWP100。")
    st.caption("92、95、98無鉛汽油分別保存各自的排放係數設定。目前係數數值相同，但未來可分別修訂。每筆活動紀錄均保留當時採用的排放係數及來源。")

    # ------------------------------------------------------
    # 九、已登錄資料與 Excel
    # ------------------------------------------------------
    st.divider()
    st.markdown('<div class="section-title">九、已登錄資料</div>', unsafe_allow_html=True)
    if st.session_state.records:
        records_df = pd.DataFrame([normalize_record(r) for r in st.session_state.records])
        st.dataframe(records_df, use_container_width=True, hide_index=True)
        st.markdown("### ✏️ 修改既有資料")
        st.caption("可直接點選表格儲存格修改內容。完成後請按下「儲存修改」。")
        edited = st.data_editor(records_df, use_container_width=True, hide_index=True, num_rows="dynamic",
                                key=f"records_editor_{st.session_state.editor_version}")
        if st.button("💾 儲存修改", use_container_width=True):
            previous = [normalize_record(r) for r in st.session_state.records]
            revised = [normalize_record(r) for r in edited.fillna("").to_dict("records")]
            internal_fields = {"資料狀態"}
            for idx, row in enumerate(revised):
                if idx >= len(previous):
                    row["資料狀態"] = "新增資料"
                    continue
                old_row = previous[idx]
                old_compare = {k: v for k, v in old_row.items() if k not in internal_fields}
                new_compare = {k: v for k, v in row.items() if k not in internal_fields}
                if old_compare != new_compare:
                    row["資料狀態"] = "修改資料"
                else:
                    row["資料狀態"] = old_row.get("資料狀態", "原始資料")
            st.session_state.records = revised
            st.session_state.editor_version += 1
            st.success("既有資料修改完成！已標記修改／新增資料，圖表會以不同顏色呈現。")
            st.rerun()
        st.divider()
        st.download_button(
            "📥 下載 Excel 檔案（範疇一、範疇二、範疇三分開）",
            export_excel(), "ESG_產業活動數據.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        if st.button("清除目前所有登錄資料"):
            st.session_state.records = []
            st.session_state.uploaded_photos = {}
            st.session_state.editor_version += 1
            st.rerun()
    else:
        st.info("目前尚無登錄資料。")