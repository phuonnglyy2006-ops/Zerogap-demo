import ipaddress
import json
import os
import re
import time
from urllib.parse import urlparse
import streamlit as st

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

DEFAULT_MODEL = "gemini-4-hydrogen"

# Danh mục căn cứ pháp lý / chuẩn mực có trong tài liệu của nhóm (KHÔNG tự bịa số điều)
LEGAL_KB = {
    "BVMT2020_D3K35": {
        "ten": "Khoản 35 Điều 3 Luật Bảo vệ môi trường 2020",
        "pham_vi": "Định nghĩa tín chỉ các-bon (quyền phát thải 1 tấn CO₂ hoặc 1 tấn CO₂ tương đương).",
        "trang_thai": "Đã trích trong tài liệu mục tiêu của nhóm — cần đối chiếu toàn văn.",
    },
    "BVMT2020_CHUNG": {
        "ten": "Luật Bảo vệ môi trường 2020 (khung chung)",
        "pham_vi": "Cơ sở pháp lý chung về kiểm kê khí nhà kính và thị trường carbon tại Việt Nam.",
        "trang_thai": "Chưa nạp toàn văn điều khoản chi tiết (cần nhóm Pháp lý bổ sung).",
    },
    "ND06_2022": {
        "ten": "Nghị định 06/2022/NĐ-CP (khung chung)",
        "pham_vi": "Quy định giảm nhẹ phát thải khí nhà kính và bảo vệ tầng ô-dôn.",
        "trang_thai": "Chưa nạp toàn văn điều khoản chi tiết (cần đối chiếu tay ở dòng 14).",
    },
    "GHG_ISO14064": {
        "ten": "GHG Protocol / ISO 14064-1:2018",
        "pham_vi": "Chuẩn mực kiểm kê, ranh giới tổ chức và định lượng phát thải Scope 1/2/3.",
        "trang_thai": "Chuẩn mực quốc tế tham chiếu.",
    },
    "ISO14068": {
        "ten": "ISO 14068-1:2023 (thay thế PAS 2060:2014)",
        "pham_vi": "Tiêu chuẩn quốc tế hiện hành đối với tuyên bố trung hòa carbon.",
        "trang_thai": "Chuẩn mực quốc tế tham chiếu (PAS 2060:2014 đã hết hiệu lực).",
    },
    "VCMI": {
        "ten": "VCMI Claims Code",
        "pham_vi": "Hướng dẫn công bố minh bạch khi sử dụng tín chỉ carbon tự nguyện.",
        "trang_thai": "Chuẩn mực quốc tế tham chiếu.",
    },
    "ICVCM_CCP": {
        "ten": "Nguyên tắc Carbon cốt lõi (CCP) của ICVCM",
        "pham_vi": "Đánh giá chất lượng và tính toàn vẹn môi trường của tín chỉ carbon.",
        "trang_thai": "Danh sách nhãn CCP thay đổi theo thời gian — cần tra lại khi chấm thật.",
    },
    "PARIS_ART6": {
        "ten": "Cơ chế Điều 6 Thỏa thuận Paris",
        "pham_vi": "Yêu cầu điều chỉnh tương ứng nhằm tránh tính trùng với NDC.",
        "trang_thai": "Chuẩn mực quốc tế tham chiếu.",
    },
    "EU_ISO14021": {
        "ten": "ISO 14021:2026 & Chỉ thị (EU) 2024/825",
        "pham_vi": "Khái niệm tuyên bố môi trường và ngăn ngừa tuyên bố xanh mơ hồ/không kiểm chứng.",
        "trang_thai": "Tham chiếu quốc tế (không trực tiếp bắt buộc tại Việt Nam).",
    },
}

# Khung 10 tiêu chí (trọng số & ngưỡng là TẠM TÍNH cho Alpha, chờ chốt dòng 10)
CRITERIA = {
    "TC1": {"ten": "Ngôn ngữ mơ hồ, tuyệt đối hóa hoặc sai thuật ngữ", "nhom": {"A", "B", "C", "D"}, "trong_so": 1},
    "TC2": {"ten": "Phạm vi tuyên bố rộng hơn phạm vi chứng minh", "nhom": {"A", "B", "C", "D"}, "trong_so": 1},
    "TC3": {"ten": "Câu chữ trung hòa carbon dựa trên bù trừ ngoài chuỗi giá trị", "nhom": {"A", "C"}, "trong_so": 2},
    "TC4": {"ten": "Truy xuất nguồn gốc và bằng chứng hủy tín chỉ carbon", "nhom": {"A", "C", "D"}, "trong_so": 2},
    "TC5": {"ten": "Chất lượng và tính toàn vẹn môi trường của tín chỉ", "nhom": {"A", "C", "D"}, "trong_so": 1},
    "TC6": {"ten": "Dữ liệu kiểm kê KNK và phương pháp định lượng", "nhom": {"A", "B", "C", "D"}, "trong_so": 1},
    "TC7": {"ten": "Xác nhận, thẩm định hoặc kiểm chứng độc lập", "nhom": {"A", "B", "C", "D"}, "trong_so": 1},
    "TC8": {"ten": "Cơ cấu tự giảm thực tế so với bù đắp trong 1 kỳ", "nhom": {"A", "D"}, "trong_so": 1},
    "TC9": {"ten": "Lộ trình khả thi và mốc trung gian cho mục tiêu tương lai", "nhom": {"B"}, "trong_so": 1},
    "TC10": {"ten": "Tương xứng với xu hướng phát thải (từ 2 năm số liệu trở lên)", "nhom": {"A", "D"}, "trong_so": 1},
}

CARBON_PHRASES = (
    "net zero", "netzero", "net-zero", "trung hòa", "trung hoa", "zero carbon",
    "zero-carbon", "carbon neutral", "carbon", "các-bon", "khí nhà kính",
    "phát thải", "co2", "co₂", "tín chỉ", "bù trừ", "bù đắp", "offset",
    "rác thải", "chôn lấp", "giảm thải", "pas 2060", "iso 14068", "iso 14064",
    "verra", "gold standard", "vcmi", "scope 1", "scope 2", "scope 3",
    "phạm vi 1", "phạm vi 2", "phạm vi 3", "trồng rừng", "trồng cây", "hấp thụ",
    "năng lượng tái tạo", "kiểm kê", "phát triển xanh", "bền vững",
    "thân thiện môi trường", "xanh 100%",
)
CARBON_WORD_REGEX = re.compile(r"\b(?:knk|rec|i-rec|irec|ccp|icvcm|ndc)\b", re.IGNORECASE)

OFFSET_PHRASES = (
    "tín chỉ", "bù trừ", "bù đắp", "offset", "verra", "gold standard",
    "quỹ", "trồng rừng", "trồng cây", "phục hồi rừng", "hấp thụ",
    "chứng chỉ năng lượng tái tạo", "điều 6",
)
OFFSET_WORD_REGEX = re.compile(r"\b(?:rec|i-rec|irec|ccp|icvcm)\b", re.IGNORECASE)

ABSOLUTE_LANGUAGE_PHRASES = (
    "100%", "hoàn toàn không phát thải", "không gây tác động", "tuyệt đối",
    "xanh sạch nhất", "zero tác động", "thân thiện tuyệt đối",
)

CORE_CLAIM_PHRASES = (
    "net zero", "netzero", "net-zero", "trung hòa", "trung hoa",
    "zero carbon", "zero-carbon", "carbon neutral", "tín chỉ",
    "bù trừ", "bù đắp", "offset", "giảm", "cắt giảm", "mục tiêu",
    "cam kết", "lộ trình", "rác thải", "chôn lấp", "kiểm kê",
    "pas 2060", "iso 14068", "phát thải", "co2", "co₂",
)

GENERAL_PR_HINTS = (
    "đồng hành", "vì tương lai", "phát triển xanh", "hành trình xanh",
    "bền vững", "thân thiện môi trường", "trách nhiệm xã hội",
)

st.set_page_config(
    page_title="ZeroGap – Bản Alpha (Dòng 9)",
    page_icon="🌱",
    layout="wide",
)


def get_config(keys: list[str], default: str = "") -> str:
    """Đọc cấu hình từ biến môi trường hoặc Streamlit Secrets (không lộ khoá ra giao diện)."""
    for key in keys:
        env_val = os.getenv(key, "").strip()
        if env_val:
            return env_val
    try:
        for key in keys:
            secret_val = str(st.secrets.get(key, "")).strip()
            if secret_val:
                return secret_val
    except Exception:
        pass
    return default


def check_api_key_status(value: str) -> tuple[bool, str]:
    """Kiểm tra khoá API có hợp lệ về hình thức hay còn là chữ giữ chỗ."""
    if not value:
        return False, "Chưa có giá trị trong `GEMINI_API_KEY`."
    if any(ch.isspace() for ch in value):
        return False, "Khoá `GEMINI_API_KEY` đang chứa khoảng trắng hoặc dấu xuống dòng."
    lower = value.lower()
    placeholders = (
        "dan_khoa_",
        "dan_ma_",
        "chuoi_ma_",
        "your_api_key",
        "replace_me",
        "khoa_api_",
    )
    if any(p in lower for p in placeholders):
        return False, "Bạn đang để chữ hướng dẫn giữ chỗ trong `Secrets`, chưa thay bằng khoá thật."
    return True, "Đã cấu hình"


def detect_single_url(text: str) -> tuple[bool, str, str]:
    """Nhận diện xem đầu vào có phải 1 đường link công khai hợp lệ không."""
    cleaned = text.strip()
    if not re.fullmatch(r"https?://\S+", cleaned, flags=re.IGNORECASE):
        return False, "", ""
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if not host or "." not in host or host in {"localhost"}:
        return True, "", "Đường link không phải trang web công khai hợp lệ (URL Context không đọc localhost/mạng nội bộ)."
    try:
        ip_obj = ipaddress.ip_address(host)
        if not ip_obj.is_global:
            return True, "", "URL Context không hỗ trợ địa chỉ IP nội bộ hoặc cục bộ."
    except ValueError:
        pass
    return True, cleaned, ""


def python_prefilter(text: str) -> dict:
    """Bước lọc bằng Python thuần: bắt tín hiệu năm, số lượng, tín chỉ/IREC và PR chung chung."""
    cleaned = " ".join(text.split())
    lower = cleaned.lower()

    if len(cleaned) < 12 or len(cleaned.split()) < 3:
        return {
            "hop_le": False,
            "ly_do_chan": "Câu tuyên bố quá ngắn (dưới 3 từ hoặc dưới 12 ký tự). Hãy nhập đầy đủ một tuyên bố.",
            "tin_hieu": {},
        }

    years = sorted(set(re.findall(r"\b(?:19|20)\d{2}\b", cleaned)))
    percents = re.findall(r"\d+(?:[.,]\d+)?\s*%", cleaned)
    quantities = re.findall(
        r"\d+(?:[.,]\d+)?\s*(?:tấn|ha|cây|tín chỉ|nhà máy|tỷ|triệu|tco2e?|co2e?|co₂e?|mwh|kwh)",
        lower,
    )
    has_carbon_kw = any(k in lower for k in CARBON_PHRASES) or bool(CARBON_WORD_REGEX.search(lower))
    mentions_offset = any(k in lower for k in OFFSET_PHRASES) or bool(OFFSET_WORD_REGEX.search(lower))
    has_abs_lang = any(k in lower for k in ABSOLUTE_LANGUAGE_PHRASES)
    has_numeric = bool(percents or quantities)
    has_multi_year_data = len(years) >= 2 and has_numeric
    has_core_claim = any(k in lower for k in CORE_CLAIM_PHRASES) or bool(OFFSET_WORD_REGEX.search(lower))
    likely_general_pr = (not has_core_claim) and any(k in lower for k in GENERAL_PR_HINTS)

    return {
        "hop_le": True,
        "can_chan_na": (not has_carbon_kw and not mentions_offset) or (likely_general_pr and not has_numeric and not mentions_offset),
        "ly_do_chan_na": (
            "Không tìm thấy từ khoá liên quan đến carbon, phát thải, mục tiêu, tín chỉ hay giảm rác thải."
            if (not has_carbon_kw and not mentions_offset)
            else "Câu chỉ chứa khẩu hiệu PR chung chung, chưa có cam kết, tín chỉ hay số liệu định lượng cụ thể."
        ),
        "tin_hieu": {
            "nam_nhac_den": years,
            "phan_tram": percents,
            "dinh_luong_khac": quantities,
            "nhac_den_tin_chi_bu_tru": mentions_offset,
            "ngon_tu_tuyet_doi": has_abs_lang,
            "co_so_lieu_dinh_luong": has_numeric,
            "co_dau_hieu_nhieu_nam": has_multi_year_data,
        },
    }


def _shared_rubric_rules() -> str:
    kb_lines = "\n".join(
        f'- "{code}": {info["ten"]} ({info["pham_vi"]})' for code, info in LEGAL_KB.items()
    )
    return f"""CÁCH PHÂN LOẠI (chọn đúng 1 giá trị cho "nhom"):
- "A": Đạt trung hòa carbon / đạt Net Zero / tuyên bố đã đạt trạng thái không phát thải.
- "B": Mục tiêu trong tương lai (cam kết Net Zero / trung hòa / giảm phát thải ở năm tương lai).
- "C": Tuyên bố liên quan đến đóng góp khí hậu / tài trợ dự án / trồng cây / quỹ / tín chỉ carbon.
- "D": Giảm phát thải hoặc giảm rác thải có định lượng cụ thể (đã đạt).
- "NA": PR chung chung hoặc không thuộc các nhóm A–D.

QUY TẮC CHẤM 10 TIÊU CHÍ (chỉ dùng giá trị: "0", "1", "2", "U", "NA"):
- "0": Đạt/minh bạch tốt theo tiêu chí.
- "1": Có một phần thông tin nhưng còn thiếu hoặc chưa rõ.
- "2": Có dấu hiệu rủi ro rõ rệt / vi phạm tiêu chí ngay trong tuyên bố hoặc bài báo.
- "U": Chưa đủ bằng chứng trong văn bản để kết luận (cần mở báo cáo gốc kiểm tra).
- "NA": Không áp dụng cho nhóm tuyên bố này.

Lưu ý tách trùng lặp (bắt buộc tuân thủ):
- TC1 (A,B,C,D): Ngôn ngữ mơ hồ, tuyệt đối hóa hoặc dùng sai thuật ngữ carbon.
- TC2 (A,B,C,D): Phạm vi tuyên bố rộng hơn phạm vi được chứng minh.
- TC3 (A,C): CHỈ xét câu chữ có cho người đọc biết trung hòa nhờ bù đắp ngoài chuỗi giá trị hay không. Không chấm lẫn cơ cấu số liệu.
- TC4 (A,C,D): Chỉ chấm khi có nhắc tín chỉ, bù trừ, quỹ, trồng cây hoặc REC/I-REC/IREC (loại B ghi NA). Đủ 5 thông tin truy xuất = 0; thiếu mã/bằng chứng hủy = 1; không nêu gì = 2.
- TC5 (A,C,D): Chất lượng tín chỉ (CCP của ICVCM, Điều 6). Chỉ chấm khi có nhắc tín chỉ/bù trừ/quỹ/trồng cây/REC/I-REC/IREC. Nếu TC4 = "2" thì TC5 ghi "NA" để tránh trừ hai lần.
- TC6 (A,B,C,D): Dữ liệu kiểm kê KNK (CO₂e, năm kiểm kê, Scope 1/2/3, ranh giới, phương pháp).
- TC7 (A,B,C,D): Xác nhận, thẩm định hoặc kiểm chứng độc lập.
- TC8 (A,D): CHỈ xét cơ cấu trong 1 kỳ (tự giảm thực tế bao nhiêu vs bù đắp bao nhiêu).
- TC9 (B): Lộ trình khả thi cho mục tiêu tương lai (năm cơ sở, mốc trung gian, biện pháp, nguồn lực, theo dõi).
- TC10 (A,D): CHỈ chấm khi có số liệu phát thải thực tế từ 2 năm trở lên; nếu không thì ghi "NA".

DANH MỤC CĂN CỨ ĐƯỢC PHÉP TRÍCH (chỉ chọn mã có trong danh sách dưới đây, KHÔNG tự bịa điều luật khác):
{kb_lines}"""


def build_text_prompt(claim_text: str, signals: dict) -> str:
    return f"""Bạn là trợ lý phân tích tuyên bố carbon của doanh nghiệp tại Việt Nam (hệ thống ZeroGap – Bản Alpha dòng 9).
Chỉ trả về DUY NHẤT 1 đối tượng JSON hợp lệ (không kèm markdown, không thêm lời dẫn ngoài JSON).

{_shared_rubric_rules()}

Tín hiệu Python đã lọc trước: {json.dumps(signals, ensure_ascii=False)}

CẤU TRÚC JSON BẮT BUỘC:
{{
  "nhom": "A|B|C|D|NA",
  "ly_do_phan_loai": "1-2 câu ngắn gọn",
  "tieu_chi": {{
    "TC1": {{"muc": "0|1|2|U|NA", "bang_chung": "trích ngắn từ câu gốc hoặc ghi không có", "ly_do": "ngắn gọn"}},
    "TC2": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC3": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC4": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC5": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC6": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC7": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC8": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC9": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC10": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}}
  }},
  "ma_can_cu": ["chọn tối đa 4 mã từ danh mục trên"],
  "can_kiem_chung_them": ["2-4 ý cần kiểm chứng tiếp trong báo cáo gốc"]
}}

Câu tuyên bố cần kiểm tra:
"{claim_text}"
"""


def build_url_prompt(url: str) -> str:
    return f"""Bạn là trợ lý phân tích tuyên bố carbon của doanh nghiệp tại Việt Nam (hệ thống ZeroGap – Bản Alpha dòng 9).
Hãy dùng công cụ `url_context` để đọc nội dung bài báo tại đường link sau:
{url}

NHIỆM VỤ:
1. Nếu KHÔNG truy cập được nội dung bài báo (bị chặn, thu phí, yêu cầu đăng nhập, trang trống hoặc lỗi), đặt `"doc_duoc_link": false`, nêu lý do vào `"ghi_chu_doc_link"`, và KHÔNG tự suy đoán hay bịa nội dung.
2. Nếu đọc được bài báo, đặt `"doc_duoc_link": true`:
   - Trích nguyên văn 1–3 câu tuyên bố carbon quan trọng nhất của doanh nghiệp vào `"tuyen_bo_trich_xuat"`.
   - Tóm tắt ngắn các số liệu/chi tiết bổ trợ trong bài (Scope, I-REC/IREC, tín chỉ, năm cơ sở, đơn vị kiểm chứng...) vào `"ngu_canh_bai_bao"`.
   - Phân loại và chấm 10 tiêu chí dựa trên toàn bộ thông tin có trong bài báo.

Chỉ trả về DUY NHẤT 1 đối tượng JSON hợp lệ (không kèm markdown, không thêm lời dẫn ngoài JSON).

{_shared_rubric_rules()}

CẤU TRÚC JSON BẮT BUỘC:
{{
  "doc_duoc_link": true,
  "ghi_chu_doc_link": "mô tả ngắn nguồn bài đọc được hoặc lý do không đọc được",
  "tuyen_bo_trich_xuat": "nguyên văn 1-3 câu tuyên bố carbon chính trong bài",
  "ngu_canh_bai_bao": "tóm tắt các dữ liệu bổ trợ trong bài (phạm vi, số liệu, năm, chứng chỉ, kiểm chứng)",
  "nhom": "A|B|C|D|NA",
  "ly_do_phan_loai": "1-2 câu ngắn gọn",
  "tieu_chi": {{
    "TC1": {{"muc": "0|1|2|U|NA", "bang_chung": "trích ngắn nguyên văn từ bài báo hoặc ghi không có", "ly_do": "ngắn gọn"}},
    "TC2": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC3": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC4": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC5": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC6": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC7": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC8": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC9": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}},
    "TC10": {{"muc": "0|1|2|U|NA", "bang_chung": "...", "ly_do": "..."}}
  }},
  "ma_can_cu": ["chọn tối đa 4 mã từ danh mục trên"],
  "can_kiem_chung_them": ["2-4 ý cần kiểm chứng tiếp trong báo cáo gốc"]
}}
"""


def parse_llm_json(raw_text: str) -> dict:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise ValueError("AI chưa trả về định dạng JSON hợp lệ.")
        return json.loads(match.group(0))


def _extract_interaction_text_and_url_meta(interaction) -> tuple[str, list[str]]:
    text = (getattr(interaction, "output_text", None) or "").strip()
    url_notes = []
    steps = getattr(interaction, "steps", None) or []
    for step in steps:
        step_type = getattr(step, "type", None)
        if not text and step_type == "model_output":
            parts = []
            for block in getattr(step, "content", None) or []:
                if getattr(block, "type", None) == "text" and getattr(block, "text", None):
                    parts.append(block.text)
            text = "\n".join(parts).strip()
        elif step_type == "url_context_result":
            raw_results = getattr(step, "result", None) or []
            if not isinstance(raw_results, (list, tuple)):
                raw_results = [raw_results]
            for item in raw_results:
                if isinstance(item, dict):
                    u = item.get("url") or item.get("retrieved_url") or ""
                    s = item.get("status") or item.get("url_retrieval_status") or ""
                else:
                    u = getattr(item, "url", None) or getattr(item, "retrieved_url", None) or ""
                    s = getattr(item, "status", None) or getattr(item, "url_retrieval_status", None) or ""
                if u or s:
                    url_notes.append(f"{u} → {s}".strip(" →"))
    return text, url_notes


def call_gemini_alpha(api_key: str, model_name: str, prompt: str, use_url_context: bool = False) -> tuple[str, list[str]]:
    """Gọi Gemini bằng Interactions API (có hỗ trợ URL Context và tự thử lại khi gặp lỗi 503)."""
    client = genai.Client(api_key=api_key)
    for attempt in range(3):
        try:
            if hasattr(client, "interactions"):
                kwargs = {
                    "model": model_name,
                    "input": prompt,
                    "response_format": {
                        "type": "text",
                        "mime_type": "application/json",
                    },
                    "store": False,
                }
                if use_url_context:
                    kwargs["tools"] = [{"type": "url_context"}]
                interaction = client.interactions.create(**kwargs)
                return _extract_interaction_text_and_url_meta(interaction)

            if use_url_context:
                raise RuntimeError(
                    "Phiên bản thư viện `google-genai` hiện tại quá cũ, chưa có Interactions API để đọc link. "
                    "Hãy cập nhật file `requirements.txt` thành `google-genai>=2.3.0` rồi Reboot app."
                )
            kwargs = {"model": model_name, "contents": prompt}
            if types is not None:
                kwargs["config"] = types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                )
            response = client.models.generate_content(**kwargs)
            return (getattr(response, "text", None) or "").strip(), []
        except Exception as e:
            err = str(e).lower()
            is_temp_503 = "503" in err or "unavailable" in err or "high demand" in err
            if is_temp_503 and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise


def apply_rules_and_score(ai_data: dict, signals: dict) -> dict:
    """Áp quy tắc NA/khử trùng lặp và tự cộng điểm bằng Python (không để AI tự cộng)."""
    nhom = str(ai_data.get("nhom", "NA")).strip().upper()
    if nhom not in {"A", "B", "C", "D", "NA"}:
        nhom = "NA"

    raw_tc = ai_data.get("tieu_chi", {}) if isinstance(ai_data.get("tieu_chi"), dict) else {}
    rows = []
    diem_dat = 0
    diem_toi_da = 0
    so_na = 0
    so_u = 0
    so_cham_duoc = 0

    tc4_entry = raw_tc.get("TC4")
    tc4_muc_raw = str(tc4_entry.get("muc", "NA")).strip().upper() if isinstance(tc4_entry, dict) else "NA"
    mentions_offset = bool(signals.get("nhac_den_tin_chi_bu_tru"))

    for code, meta in CRITERIA.items():
        entry = raw_tc.get(code, {}) if isinstance(raw_tc.get(code), dict) else {}
        muc = str(entry.get("muc", "U")).strip().upper()
        if muc not in {"0", "1", "2", "U", "NA"}:
            muc = "U"
        ly_do = str(entry.get("ly_do", "")).strip()
        bang_chung = str(entry.get("bang_chung", "")).strip()
        ghi_chu_py = ""

        if nhom == "NA" or nhom not in meta["nhom"]:
            if muc != "NA":
                ghi_chu_py = f"Python chuyển NA (không áp dụng cho nhóm {nhom})"
            muc = "NA"
        elif code in {"TC4", "TC5"} and not mentions_offset:
            if muc != "NA":
                ghi_chu_py = "Python chuyển NA (không nhắc tín chỉ/bù trừ/quỹ/trồng cây/REC/IREC)"
            muc = "NA"
        elif code == "TC5" and tc4_muc_raw == "2":
            if muc != "NA":
                ghi_chu_py = "Python chuyển NA (TC4 = 2, tránh trừ hai lần)"
            muc = "NA"
        elif code == "TC10" and not signals.get("co_dau_hieu_nhieu_nam"):
            if muc != "NA":
                ghi_chu_py = "Python chuyển NA (chưa thấy số liệu từ 2 năm trở lên)"
            muc = "NA"

        w = meta["trong_so"]
        diem_tc = None
        if muc in {"0", "1", "2"}:
            diem_tc = int(muc) * w
            diem_dat += diem_tc
            diem_toi_da += 2 * w
            so_cham_duoc += 1
        elif muc == "NA":
            so_na += 1
        elif muc == "U":
            so_u += 1

        rows.append({
            "Mã": code,
            "Tiêu chí": meta["ten"],
            "Trọng số": f"x{w}",
            "Mức": muc,
            "Điểm quy đổi": "-" if diem_tc is None else f"{diem_tc}/{2*w}",
            "Bằng chứng trích dẫn": bang_chung or "—",
            "Nhận xét": f"{ly_do} ({ghi_chu_py})" if ghi_chu_py else ly_do,
        })

    if nhom == "NA":
        ty_le = None
        xep_muc = "Không chấm (PR chung chung / ngoài A–D)"
    elif so_cham_duoc < 2 or diem_toi_da == 0:
        ty_le = None
        xep_muc = "Chưa đủ dữ liệu để xếp mức (nhiều mục U/NA)"
    else:
        ty_le = round((diem_dat / diem_toi_da) * 100, 1)
        if ty_le < 33:
            xep_muc = "Cảnh báo THẤP (tạm tính)"
        elif ty_le < 67:
            xep_muc = "Cảnh báo TRUNG BÌNH (tạm tính)"
        else:
            xep_muc = "Cảnh báo CAO (tạm tính)"

    valid_refs = []
    seen = set()
    for ref in ai_data.get("ma_can_cu", []) if isinstance(ai_data.get("ma_can_cu"), list) else []:
        key = str(ref).strip()
        if key in LEGAL_KB and key not in seen:
            valid_refs.append({"ma": key, **LEGAL_KB[key]})
            seen.add(key)

    return {
        "nhom": nhom,
        "ly_do_phan_loai": str(ai_data.get("ly_do_phan_loai", "")).strip(),
        "bang_tieu_chi": rows,
        "diem_dat": diem_dat,
        "diem_toi_da": diem_toi_da,
        "ty_le_phan_tram": ty_le,
        "xep_muc": xep_muc,
        "so_cham_duoc": so_cham_duoc,
        "so_na": so_na,
        "so_u": so_u,
        "can_cu": valid_refs,
        "can_kiem_chung_them": ai_data.get("can_kiem_chung_them", []) if isinstance(ai_data.get("can_kiem_chung_them"), list) else [],
    }


def render_result(result: dict, url_notes: list[str] | None = None, extracted_claim: str = "", article_ctx: str = ""):
    if url_notes:
        with st.expander("Trạng thái đọc link (URL Context)", expanded=False):
            for note in url_notes:
                st.write(f"- {note}")
    if extracted_claim:
        st.markdown("### Tuyên bố chính trích từ bài báo")
        st.info(extracted_claim)
        if article_ctx:
            st.caption(f"**Bối cảnh/số liệu bổ trợ đọc được từ bài:** {article_ctx}")

    st.markdown("### Phân loại & cảnh báo (tính bởi Python)")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Nhóm", result["nhom"])
    c2.metric(
        "Điểm rủi ro",
        "—" if result["ty_le_phan_tram"] is None else f"{result['diem_dat']}/{result['diem_toi_da']}",
    )
    c3.metric(
        "Tỷ lệ",
        "—" if result["ty_le_phan_tram"] is None else f"{result['ty_le_phan_tram']}%",
    )
    c4.metric("Số tiêu chí U / NA", f"{result['so_u']} U · {result['so_na']} NA")

    st.write(f"**Mức cảnh báo:** {result['xep_muc']}")
    st.write(f"**Lý do phân loại:** {result['ly_do_phan_loai']}")

    st.markdown("### Chi tiết 10 tiêu chí")
    st.dataframe(result["bang_tieu_chi"], hide_index=True)

    st.markdown("### Căn cứ pháp lý / chuẩn mực liên quan")
    if result["can_cu"]:
        for ref in result["can_cu"]:
            st.markdown(f"- **{ref['ten']}**: {ref['pham_vi']} *({ref['trang_thai']})*")
    else:
        st.write("Chưa có căn cứ phù hợp trong danh mục tạm thời — cần nhóm Pháp lý bổ sung toàn văn.")

    if result["can_kiem_chung_them"]:
        st.markdown("### Thông tin cần kiểm chứng thêm")
        for item in result["can_kiem_chung_them"]:
            st.markdown(f"- {item}")

    st.warning(
        "Đây là kết quả **cảnh báo sơ bộ** của Bản Alpha (dòng 9), không phải kết luận pháp lý. "
        "Nhóm Pháp lý Việt Nam cần đối chiếu tay 100% trích dẫn (dòng 14) và chốt công thức/ngưỡng điểm chính thức (dòng 10)."
    )
    with st.expander("Xem JSON thô (dùng lưu nhật ký thử nghiệm dòng 11 & 13)"):
        st.json(result)


def show_api_error(err_msg: str, model_name: str):
    st.error(f"Gọi API chưa thành công: {err_msg}")
    err_lower = err_msg.lower()
    if "401" in err_lower or "403" in err_lower or "api_key_invalid" in err_lower or "api key" in err_lower:
        st.info("Gợi ý: Kiểm tra lại khoá `GEMINI_API_KEY` trong Secrets (đúng khoá mới còn hiệu lực, không dư dấu cách) rồi **Reboot app**.")
    elif "404" in err_lower or "not found" in err_lower:
        st.info(f"Gợi ý: Mã model `{model_name}` có thể chưa đúng với tài khoản hiện tại.")
    elif "503" in err_lower or "unavailable" in err_lower or "high demand" in err_lower:
        st.info(f"Gợi ý: Model `{model_name}` đang quá tải tạm thời trên máy chủ Google (đã tự thử lại 3 lần). Chờ vài phút thử lại hoặc đổi tạm `GEMINI_MODEL` trong Secrets sang mã model khác đang có trong Google AI Studio.")
    elif "429" in err_lower or "quota" in err_lower or "rate" in err_lower:
        st.info("Gợi ý: Có thể đã chạm hạn mức lượt gọi API. Chờ khoảng 1 phút rồi thử lại.")


# --- GIAO DIỆN STREAMLIT ---
api_key = get_config(["GEMINI_API_KEY", "GOOGLE_API_KEY"])
model_name = get_config(["GEMINI_MODEL"], default=DEFAULT_MODEL)
if "dan_ma" in model_name.lower() or not model_name:
    model_name = DEFAULT_MODEL

key_ready, key_status_msg = check_api_key_status(api_key)

st.title("ZeroGap – Bản Alpha kiểm chứng tuyên bố carbon")
st.caption(
    "Hỗ trợ cả **dán câu tuyên bố** và **dán 1 link bài báo công khai** (qua URL Context của Gemini). "
    "Không yêu cầu tài khoản hay dữ liệu cá nhân."
)

with st.sidebar:
    st.subheader("Trạng thái hệ thống")
    if key_ready:
        st.success(f"Khoá API: {key_status_msg}")
    else:
        st.error(f"Khoá API: {key_status_msg}")
    st.write(f"**Model:** `{model_name}`")
    st.divider()
    st.markdown(
        "**5 nhóm phân loại:**\n"
        "- **A:** Đạt trung hòa / Net Zero\n"
        "- **B:** Mục tiêu tương lai\n"
        "- **C:** Đóng góp khí hậu / tín chỉ\n"
        "- **D:** Giảm phát thải / rác thải có định lượng\n"
        "- **NA:** PR chung chung / ngoài A–D"
    )
    st.caption(
        "Lưu ý Alpha: Trọng số x2 (TC3, TC4), xử lý U/NA và ngưỡng cảnh báo (33% / 67%) là **tạm tính**, "
        "cần nhóm chốt chính thức ở dòng 10."
    )

with st.expander("Mẫu để thử nhanh (câu tuyên bố hoặc link)"):
    st.markdown(
        "- *https://vnexpress.net/doanh-nghiep-phap-so-huu-6-nha-may-zero-carbon-o-viet-nam-5098471.html*\n"
        "- *Cà phê X đạt trung hòa carbon nhờ mua 5.000 tín chỉ Verra.*\n"
        "- *Saint-Gobain đặt mục tiêu trung hòa carbon (Net Zero) vào năm 2050, hiện có 11 nhà máy ở Việt Nam.*\n"
        "- *Chúng tôi luôn đồng hành cùng hành trình phát triển xanh và bền vững vì tương lai.*"
    )

raw_input = st.text_area(
    "Nhập 1 câu tuyên bố carbon HOẶC dán 1 link bài báo công khai (`https://...`):",
    height=130,
    placeholder="Ví dụ: https://vnexpress.net/... hoặc dán trực tiếp đoạn tuyên bố của doanh nghiệp.",
)
force_ai = st.checkbox(
    "Vẫn gửi AI kiểm tra dù bộ lọc Python nhận diện là PR chung chung / ngoài chủ đề carbon (chỉ áp dụng khi dán văn bản)",
    value=False,
)

if st.button("Kiểm tra theo quy trình Alpha", type="primary"):
    is_url, valid_url, url_err = detect_single_url(raw_input)

    if is_url:
        st.caption("Chế độ tự nhận diện: **Đọc link bài báo (URL Context)**")
        if url_err:
            st.warning(url_err)
        elif genai is None:
            st.error("Thiếu thư viện `google-genai`. Kiểm tra lại file `requirements.txt`.")
        elif not key_ready:
            st.error(
                f"Chưa sẵn sàng gọi API: {key_status_msg} "
                "Vào **Manage app → ⋮ → Settings → Secrets**, dán khoá thật vào dòng `GEMINI_API_KEY` rồi bấm **Save changes** và **Reboot app**."
            )
        else:
            with st.spinner("Đang đọc bài báo qua URL Context, trích tuyên bố và chấm 10 tiêu chí..."):
                try:
                    raw_text, url_notes = call_gemini_alpha(
                        api_key=api_key,
                        model_name=model_name,
                        prompt=build_url_prompt(valid_url),
                        use_url_context=True,
                    )
                    if not raw_text:
                        st.warning("AI đã phản hồi nhưng không có nội dung văn bản. Bạn thử bấm lại.")
                    else:
                        ai_data = parse_llm_json(raw_text)
                        if not ai_data.get("doc_duoc_link", True):
                            reason = ai_data.get("ghi_chu_doc_link") or "Trang web không truy cập được (có thể bị chặn hoặc yêu cầu đăng nhập)."
                            st.error(f"Chưa đọc được nội dung bài báo: {reason}")
                            st.info("Gợi ý: Bạn hãy mở bài báo, copy đoạn tuyên bố carbon của doanh nghiệp và dán trực tiếp vào ô nhập phía trên.")
                        else:
                            extracted_claim = str(ai_data.get("tuyen_bo_trich_xuat", "")).strip()
                            article_ctx = str(ai_data.get("ngu_canh_bai_bao", "")).strip()
                            combined = f"{extracted_claim} {article_ctx}".strip()
                            prefilter = python_prefilter(combined if combined else extracted_claim)
                            with st.expander("Xem tín hiệu Python bóc tách từ nội dung bài báo", expanded=False):
                                st.json(prefilter.get("tin_hieu", {}))
                            result = apply_rules_and_score(ai_data, prefilter.get("tin_hieu", {}))
                            render_result(result, url_notes=url_notes, extracted_claim=extracted_claim, article_ctx=article_ctx)
                except Exception as e:
                    show_api_error(str(e), model_name)
    else:
        st.caption("Chế độ tự nhận diện: **Kiểm tra trực tiếp câu tuyên bố**")
        prefilter = python_prefilter(raw_input)
        if not prefilter["hop_le"]:
            st.warning(prefilter["ly_do_chan"])
        else:
            st.markdown("### Bước 1 — Kết quả lọc trước bằng Python")
            with st.expander("Xem tín hiệu Python bóc tách được", expanded=False):
                st.json(prefilter["tin_hieu"])

            if prefilter["can_chan_na"] and not force_ai:
                st.info(
                    f"**Phân loại nhanh: NA** — {prefilter['ly_do_chan_na']} "
                    "Hệ thống dừng tại bước Python để tiết kiệm lượt gọi AI. "
                    "Nếu vẫn muốn AI kiểm tra sâu, tích ô phía trên nút **Kiểm tra**."
                )
            elif genai is None:
                st.error("Thiếu thư viện `google-genai`. Kiểm tra lại file `requirements.txt`.")
            elif not key_ready:
                st.error(
                    f"Chưa sẵn sàng gọi API: {key_status_msg} "
                    "Vào **Manage app → ⋮ → Settings → Secrets**, dán khoá thật vào dòng `GEMINI_API_KEY` rồi bấm **Save changes** và **Reboot app**."
                )
            else:
                with st.spinner("Đang gọi AI chấm 10 tiêu chí và đối chiếu căn cứ..."):
                    try:
                        raw_text, _ = call_gemini_alpha(
                            api_key=api_key,
                            model_name=model_name,
                            prompt=build_text_prompt(raw_input.strip(), prefilter["tin_hieu"]),
                            use_url_context=False,
                        )
                        if not raw_text:
                            st.warning("AI đã phản hồi nhưng không có nội dung văn bản. Bạn thử bấm lại.")
                        else:
                            ai_data = parse_llm_json(raw_text)
                            result = apply_rules_and_score(ai_data, prefilter["tin_hieu"])
                            render_result(result)
                    except Exception as e:
                        show_api_error(str(e), model_name)
