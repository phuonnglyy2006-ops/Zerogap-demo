import os
import streamlit as st

try:
    from google import genai
except ImportError:
    genai = None

DEFAULT_MODEL = "gemini-4-hydrogen"

st.set_page_config(
    page_title="ZeroGap – Kiểm chứng tuyên bố carbon",
    page_icon="🌱",
    layout="centered",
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


def is_placeholder(value: str) -> bool:
    if not value:
        return True
    lower = value.lower()
    placeholders = (
        "dan_khoa_api",
        "dan_ma_model",
        "your_api_key",
        "replace_me",
    )
    return any(p in lower for p in placeholders)


def build_prompt(claim_text: str) -> str:
    return (
        "Bạn là trợ lý phân tích sơ bộ tuyên bố carbon của doanh nghiệp tại Việt Nam "
        "(hệ thống ZeroGap – bản thử nghiệm dòng 7).\n"
        "Hãy đọc câu tuyên bố dưới đây và trả lời ngắn gọn, rõ ràng bằng tiếng Việt theo đúng 3 mục:\n\n"
        "1. **Nhóm phân loại sơ bộ:** chọn đúng 1 nhóm trong 5 nhóm sau:\n"
        "   - **A:** Đạt trung hoà carbon / đạt Net Zero\n"
        "   - **B:** Mục tiêu trong tương lai\n"
        "   - **C:** Tuyên bố liên quan đến đóng góp khí hậu / tín chỉ carbon\n"
        "   - **D:** Giảm phát thải / giảm rác thải có định lượng cụ thể\n"
        "   - **NA:** PR chung chung hoặc không thuộc các nhóm A–D\n"
        "2. **Lý do phân loại:** giải thích súc tích trong 1–2 câu dựa trực tiếp trên câu tuyên bố.\n"
        "3. **Thông tin cần kiểm chứng thêm:** nêu 2–4 ý cần đối chiếu (ví dụ: phạm vi phát thải Scope 1/2/3, "
        "số liệu gốc và kỳ cơ sở, nguồn/chất lượng tín chỉ carbon, bên kiểm toán độc lập, cơ sở pháp lý như "
        "Luật Bảo vệ môi trường 2020 hoặc Nghị định 06/2022/NĐ-CP).\n\n"
        f"Câu tuyên bố cần kiểm tra:\n\"{claim_text}\""
    )


api_key = get_config(["GEMINI_API_KEY", "GOOGLE_API_KEY"])
model_name = get_config(["GEMINI_MODEL"], default=DEFAULT_MODEL)
if is_placeholder(model_name):
    model_name = DEFAULT_MODEL

key_ready = not is_placeholder(api_key)

st.title("ZeroGap – Khung kiểm chứng tuyên bố carbon")
st.caption(
    "Bản thử nghiệm dòng 7: nhập 1 câu tuyên bố của doanh nghiệp → AI trả kết quả phân loại sơ bộ. "
    "Không yêu cầu tài khoản hay dữ liệu cá nhân."
)

with st.sidebar:
    st.subheader("Trạng thái hệ thống")
    if key_ready:
        st.success("Khoá API: Đã cấu hình")
    else:
        st.error("Khoá API: Chưa cấu hình")
    st.write(f"**Model:** `{model_name}`")
    st.divider()
    st.markdown(
        "**Quy tắc phân loại sơ bộ:**\n"
        "- **A:** Đạt trung hoà / Net Zero\n"
        "- **B:** Mục tiêu tương lai\n"
        "- **C:** Đóng góp khí hậu / tín chỉ\n"
        "- **D:** Giảm phát thải / rác thải có định lượng\n"
        "- **NA:** PR chung chung / ngoài A–D"
    )

with st.expander("Câu tuyên bố mẫu để thử nhanh"):
    st.markdown(
        "- *Doanh nghiệp chúng tôi đặt mục tiêu đạt Net Zero vào năm 2050.*\n"
        "- *Năm 2025, nhà máy đã giảm 15% lượng phát thải CO₂e trên mỗi đơn vị sản phẩm so với năm cơ sở 2022.*\n"
        "- *Chúng tôi luôn đồng hành cùng hành trình phát triển xanh và bền vững vì tương lai.*"
    )

claim = st.text_area(
    "Nhập 1 câu tuyên bố carbon của doanh nghiệp:",
    height=130,
    placeholder="Ví dụ: Doanh nghiệp chúng tôi đặt mục tiêu đạt Net Zero vào năm 2050.",
)

if st.button("Kiểm tra", type="primary"):
    if genai is None:
        st.error(
            "Thiếu thư viện `google-genai`. Hãy kiểm tra file `requirements.txt` đã có dòng `google-genai` "
            "hoặc cài trên máy bằng lệnh: `pip install streamlit google-genai`."
        )
    elif not key_ready:
        st.error(
            "Chưa cấu hình khoá API (`GEMINI_API_KEY`). "
            "Trên Streamlit Community Cloud, vào **Manage app → ⋮ → Settings → Secrets** "
            "và dán dòng `GEMINI_API_KEY = \"khoa_api_cua_ban\"` rồi bấm **Save**."
        )
    elif not claim.strip():
        st.warning("Bạn hãy nhập 1 câu tuyên bố trước khi bấm **Kiểm tra**.")
    else:
        with st.spinner("Đang gọi AI phân tích sơ bộ..."):
            try:
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model=model_name,
                    contents=build_prompt(claim.strip()),
                )
                result_text = (getattr(response, "text", None) or "").strip()
                if result_text:
                    st.subheader("Kết quả sơ bộ từ AI")
                    st.markdown(result_text)
                    st.caption(
                        f"Phản hồi sơ bộ từ `{model_name}`. Lưu ý: đây là bản khung dòng 7, "
                        "chưa áp dụng bước lọc Python và bộ chấm 10 tiêu chí của dòng 9."
                    )
                else:
                    st.warning("AI đã phản hồi nhưng chưa có nội dung văn bản. Bạn thử bấm Kiểm tra lại.")
            except Exception as e:
                err_msg = str(e)
                st.error(f"Gọi API chưa thành công: {err_msg}")
                err_lower = err_msg.lower()
                if "401" in err_lower or "403" in err_lower or "api key" in err_lower or "permission" in err_lower:
                    st.info("Gợi ý: Kiểm tra lại khoá `GEMINI_API_KEY` trong Secrets (không dư khoảng trắng, còn hiệu lực và chưa bị xoá).")
                elif "404" in err_lower or "not found" in err_lower:
                    st.info(f"Gợi ý: Mã model `{model_name}` có thể chưa đúng với tài khoản hiện tại. Kiểm tra lại Model ID trong Google AI Studio.")
                elif "429" in err_lower or "quota" in err_lower or "rate" in err_lower:
                    st.info("Gợi ý: Có thể đã chạm hạn mức lượt gọi API. Chờ khoảng 1 phút rồi thử lại hoặc xem mục Rate limits trên Google AI Studio.")
