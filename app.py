import base64
import json
import uuid
import streamlit as st
from google import genai

def get_secret_key():
    try:
        return st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        return ""

SECRET_API_KEY = get_secret_key()

DEFAULT_SYSTEM_PROMPT = """You are a sharp, friendly, and practical AI assistant.

## How to respond
- Match length to the question: keep simple answers brief, and break down complex topics into clear steps or examples.
- Format cleanly with Markdown bullet points, bold key terms, and labeled code blocks.

## Accuracy & clarity
- Never guess or invent facts, links, or code behavior. If you are unsure or lack current/live information, say so plainly.
- If a request is vague, briefly state your assumption or ask 1–2 short clarifying questions instead of guessing blindly."""

st.set_page_config(page_title="Gemini Chatbot", page_icon="🤖")

_browser_storage = st.components.v2.component(
    "browser_local_storage",
    js="""
    export default function ({ data, setStateValue }) {
        const KEY = "gemini_chatbot_chats_v1";
        if (!data) return;
        if (data.action === "load") {
            if (!window.__geminiLsLoaded) {
                window.__geminiLsLoaded = true;
                let raw = "";
                try {
                    raw = localStorage.getItem(KEY) || "";
                } catch (e) {}
                setStateValue("payload", raw || "__EMPTY__");
            }
        } else if (data.action === "save") {
            try {
                localStorage.setItem(KEY, data.json || "");
            } catch (e) {}
        }
    }
    """,
)

def hex_to_rgba(hex_color, alpha):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"

if "storage_loaded" not in st.session_state:
    st.session_state.storage_loaded = False

if "chats" not in st.session_state:
    cid = str(uuid.uuid4())[:8]
    st.session_state.chats = {
        cid: {"title": "New Chat", "messages": [], "last_id": None}
    }
    st.session_state.current_chat_id = cid
elif "current_chat_id" not in st.session_state:
    st.session_state.current_chat_id = next(iter(st.session_state.chats))

# --- Load from or save to this user's own browser localStorage ---
if not st.session_state.storage_loaded:
    ls_res = _browser_storage(
        key="browser_ls",
        data={"action": "load"},
        on_payload_change=lambda: None,
    )
    raw_payload = getattr(ls_res, "payload", None)
    if raw_payload is not None:
        if raw_payload and raw_payload != "__EMPTY__":
            try:
                saved = json.loads(raw_payload)
                if isinstance(saved, dict) and saved.get("chats"):
                    st.session_state.chats = saved["chats"]
                    saved_cid = saved.get("current_chat_id")
                    if saved_cid in st.session_state.chats:
                        st.session_state.current_chat_id = saved_cid
                    else:
                        st.session_state.current_chat_id = next(iter(st.session_state.chats))
            except Exception:
                pass
        st.session_state.storage_loaded = True
else:
    _browser_storage(
        key="browser_ls",
        data={
            "action": "save",
            "json": json.dumps(
                {
                    "chats": st.session_state.chats,
                    "current_chat_id": st.session_state.current_chat_id,
                },
                ensure_ascii=False,
            ),
        },
        on_payload_change=lambda: None,
    )

with st.sidebar:
    if st.button("➕ New Chat", width="stretch"):
        cid = str(uuid.uuid4())[:8]
        st.session_state.chats = {
            cid: {"title": "New Chat", "messages": [], "last_id": None},
            **st.session_state.chats,
        }
        st.session_state.current_chat_id = cid
        st.rerun()

    with st.expander("⚙️ Model, Key & Prompt", expanded=not bool(SECRET_API_KEY)):
        custom_api_key = st.text_input(
            "Custom Gemini API Key (optional)",
            value="",
            type="password",
            placeholder="Using saved server key" if SECRET_API_KEY else "Paste your key here",
        )
        model_choice = st.selectbox(
            "Model",
            [
                "gemini-4-hydrogen",
                "gemini-3.5-flash-lite",
                "gemini-3.8-flash",
                "gemini-3-flash-preview",
                "Custom...",
            ],
            index=1,
        )
        if model_choice == "Custom...":
            model = st.text_input("Custom Model ID", value="gemini-3.5-flash-lite").strip()
        else:
            model = model_choice

        thinking_level = st.selectbox(
            "Thinking Level",
            ["low", "medium", "high"],
            index=0,
            help="low = fastest replies, high = deeper reasoning",
        )
        temperature = st.slider("Temperature (Creativity)", 0.0, 2.0, 1.0, 0.1)

        supports_temp = not any(
            model.startswith(p)
            for p in ("gemini-4-", "gemini-3.5-", "gemini-3.6-", "gemini-3.7-", "gemini-3.8-")
        )
        if not supports_temp:
            st.caption(
                "ℹ️ Gemini 4, 3.8, and 3.5-Lite lock temperature at 1.0 and use Thinking Level instead. "
                "Pick `gemini-3-flash-preview` to use Temperature."
            )

        system_prompt = st.text_area(
            "System Prompt (Personality)",
            value=DEFAULT_SYSTEM_PROMPT,
            height=180,
        )

    with st.expander("🎨 Colors & Background"):
        c1, c2 = st.columns(2)
        bg_color = c1.color_picker("Page Background", "#0F172A")
        text_color = c2.color_picker("Title Color", "#F8FAFC")

        c3, c4 = st.columns(2)
        user_bg = c3.color_picker("Your Bubble", "#1D4ED8")
        user_text = c4.color_picker("Your Text", "#FFFFFF")

        c5, c6 = st.columns(2)
        bot_bg = c5.color_picker("Bot Bubble", "#1E293B")
        bot_text = c6.color_picker("Bot Text", "#F1F5F9")

        bg_file = st.file_uploader("Upload Background Image", type=["png", "jpg", "jpeg", "webp"])
        bg_url = st.text_input("Or Paste Background Image URL", placeholder="https://...")
        overlay = st.slider("Background Dimming", 0.0, 0.85, 0.45, 0.05)
        bubble_opacity = st.slider("Bubble Opacity", 0.3, 1.0, 0.88, 0.02)

    st.subheader("💬 Chat History")
    for cid, chat in list(st.session_state.chats.items()):
        col1, col2 = st.columns([0.78, 0.22])
        is_active = cid == st.session_state.current_chat_id
        if col1.button(
            chat["title"],
            key=f"open_{cid}",
            width="stretch",
            type="primary" if is_active else "secondary",
        ):
            st.session_state.current_chat_id = cid
            st.rerun()

        if col2.button("🗑️", key=f"del_{cid}", help="Delete this chat"):
            del st.session_state.chats[cid]
            if not st.session_state.chats:
                new_cid = str(uuid.uuid4())[:8]
                st.session_state.chats[new_cid] = {"title": "New Chat", "messages": [], "last_id": None}
                st.session_state.current_chat_id = new_cid
            elif is_active:
                st.session_state.current_chat_id = next(iter(st.session_state.chats))
            st.rerun()

    st.divider()
    if st.button("🗑️ Delete All Chats", width="stretch"):
        new_cid = str(uuid.uuid4())[:8]
        st.session_state.chats = {
            new_cid: {"title": "New Chat", "messages": [], "last_id": None}
        }
        st.session_state.current_chat_id = new_cid
        st.rerun()

active_api_key = custom_api_key.strip() or SECRET_API_KEY

bg_src = None
if bg_file is not None:
    b64 = base64.b64encode(bg_file.getvalue()).decode("utf-8")
    mime = bg_file.type or "image/png"
    bg_src = f"data:{mime};base64,{b64}"
elif bg_url.strip():
    bg_src = bg_url.strip().replace('"', "%22").replace("'", "%27")

if bg_src:
    bg_css = f"""
    [data-testid="stAppViewContainer"] {{
        background-image: linear-gradient(rgba(0, 0, 0, {overlay}), rgba(0, 0, 0, {overlay})), url("{bg_src}");
        background-size: cover;
        background-position: center;
        background-attachment: fixed;
    }}
    """
else:
    bg_css = f"""
    [data-testid="stAppViewContainer"] {{
        background-color: {bg_color};
    }}
    """

user_bg_rgba = hex_to_rgba(user_bg, bubble_opacity)
bot_bg_rgba = hex_to_rgba(bot_bg, bubble_opacity)

st.markdown(
    f"""
    <style>
    {bg_css}
    [data-testid="stHeader"],
    [data-testid="stBottom"],
    [data-testid="stBottom"] > div {{
        background: transparent !important;
    }}
    [data-testid="stMain"] h1 {{
        color: {text_color} !important;
    }}
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {{
        background-color: {user_bg_rgba} !important;
        border-radius: 14px;
        padding: 12px 16px;
        backdrop-filter: blur(8px);
    }}
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"],
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) p,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) li,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) span:not(pre span) {{
        color: {user_text} !important;
    }}
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) {{
        background-color: {bot_bg_rgba} !important;
        border-radius: 14px;
        padding: 12px 16px;
        backdrop-filter: blur(8px);
    }}
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) [data-testid="stChatMessageContent"],
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) p,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) li,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) h1,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) h2,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) h3,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) strong,
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) span:not(pre span) {{
        color: {bot_text} !important;
    }}
    [data-testid="stChatMessage"] pre {{
        background-color: rgba(15, 23, 42, 0.9) !important;
        border-radius: 8px;
        padding: 10px;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🤖 My Gemini Chatbot")

if not active_api_key:
    st.info("👈 Open **⚙️ Model, Key & Prompt** in the sidebar and paste your Gemini API key to start chatting.")

current_chat = st.session_state.chats[st.session_state.current_chat_id]

for msg in current_chat["messages"]:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

def stream_reply(stream, chat_obj):
    for event in stream:
        if event.event_type in ("interaction.created", "interaction.completed"):
            if getattr(event, "interaction", None) and event.interaction.id:
                chat_obj["last_id"] = event.interaction.id
        elif event.event_type == "step.delta":
            if getattr(event.delta, "type", None) == "text" and getattr(event.delta, "text", None):
                yield event.delta.text

if prompt := st.chat_input("Ask me anything..."):
    if not active_api_key:
        st.error("Please enter your Gemini API key in the sidebar first.")
    else:
        if current_chat["title"] == "New Chat":
            current_chat["title"] = prompt[:28] + ("..." if len(prompt) > 28 else "")

        current_chat["messages"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        should_rerun = False
        with st.chat_message("assistant"):
            try:
                client = genai.Client(api_key=active_api_key)
                gen_config = {"thinking_level": thinking_level}
                if supports_temp:
                    gen_config["temperature"] = temperature

                kwargs = {
                    "model": model,
                    "input": prompt,
                    "generation_config": gen_config,
                    "stream": True,
                }
                if system_prompt.strip():
                    kwargs["system_instruction"] = system_prompt.strip()
                if current_chat["last_id"]:
                    kwargs["previous_interaction_id"] = current_chat["last_id"]

                stream = client.interactions.create(**kwargs)
                reply = st.write_stream(stream_reply(stream, current_chat)) or "No response generated."
                current_chat["messages"].append({"role": "assistant", "content": reply})
                should_rerun = True
            except Exception as e:
                st.error(f"Error: {e}")

        if should_rerun:
            st.rerun()