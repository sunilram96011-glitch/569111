import asyncio
import os
import re
import uuid
import edge_tts
import streamlit as st
from pydub import AudioSegment
import sys
from unittest.mock import MagicMock
sys.modules['audioop'] = MagicMock()

st.set_page_config(page_title="Script-to-Audio Studio Pro", page_icon="🎙️", layout="wide")

OUTPUT_DIR = "generated_audio"
os.makedirs(OUTPUT_DIR, exist_ok=True)

if "history" not in st.session_state:
    st.session_state.history = []

VOICES = {
    "Madhur (Hindi Male)": "hi-IN-MadhurNeural",
    "Swara (Hindi Female)": "hi-IN-SwaraNeural",
    "Christopher (English Male)": "en-US-ChristopherNeural",
    "Aria (English Female)": "en-US-AriaNeural",
}

PRESETS = {
    "Custom (मैनुअल सेटिंग)": {"rate": 0, "pitch": 0},
    "Storytelling (कहानी / धीमी और गहरी आवाज़)": {"rate": -10, "pitch": -4},
    "News / Explainer (तेज़ और स्पष्ट)": {"rate": 10, "pitch": 2},
    "Energetic / Promo (जोशीली आवाज़)": {"rate": 15, "pitch": 6},
    "Calm / Meditation (शांत आवाज़)": {"rate": -20, "pitch": -6},
}


def format_rate_or_pitch(val: int) -> str:
    return f"+{val}%" if val >= 0 else f"{val}%"


def format_pitch(val: int) -> str:
    return f"+{val}Hz" if val >= 0 else f"{val}Hz"


def auto_format_script(text: str, sentence_pause: float, para_pause: float) -> str:
    """वाक्यों और पैराग्राफ के अंत में अपने आप पॉज़ टैग जोड़ता है।"""
    # पैराग्राफ ब्रेक (डबल न्यूलाइन) को पैराग्राफ पॉज़ से बदलें
    text = re.sub(r"\n\s*\n+", f" [pause {para_pause}s]\n\n", text.strip())
    # पूर्ण विराम (।), प्रश्नवाचक (?), विस्मयादिबोधक (!) और डॉट (.) के बाद वाक्य पॉज़ जोड़ें (यदि पहले से पॉज़ न हो)
    text = re.sub(r"([।?!\.])(\s+)(?!\[pause)", rf"\1 [pause {sentence_pause}s]\2", text)
    return text


async def tts_to_file(text: str, voice: str, rate: int, pitch: int, out_path: str):
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=format_rate_or_pitch(rate),
        pitch=format_pitch(pitch),
    )
    await communicate.save(out_path)


def build_audio_with_pauses(
    script: str,
    default_voice: str,
    rate: int,
    pitch: int,
    auto_pause_enabled: bool,
    sentence_pause: float,
    para_pause: float,
    export_format: str,
) -> str:
    if auto_pause_enabled:
        script = auto_format_script(script, sentence_pause, para_pause)

    # `[pause 2s]` या `[voice:Swara]` जैसे टैग्स को अलग करता है
    tokens = re.split(
        r"(\[\s*pause\s+\d+(?:\.\d+)?\s*s\s*\]|\[\s*voice\s*:\s*[a-zA-Z]+\s*\])",
        script,
        flags=re.IGNORECASE,
    )
    combined = AudioSegment.silent(duration=0)
    temp_files = []
    current_voice = default_voice

    voice_shortcuts = {
        "madhur": "hi-IN-MadhurNeural",
        "swara": "hi-IN-SwaraNeural",
        "christopher": "en-US-ChristopherNeural",
        "aria": "en-US-AriaNeural",
    }

    try:
        for token in tokens:
            part = token.strip()
            if not part:
                continue

            pause_match = re.fullmatch(
                r"\[\s*pause\s+(\d+(?:\.\d+)?)\s*s\s*\]", part, flags=re.IGNORECASE
            )
            voice_match = re.fullmatch(
                r"\[\s*voice\s*:\s*([a-zA-Z]+)\s*\]", part, flags=re.IGNORECASE
            )

            if pause_match:
                seconds = float(pause_match.group(1))
                combined += AudioSegment.silent(duration=int(seconds * 1000))
            elif voice_match:
                v_key = voice_match.group(1).lower()
                if v_key in voice_shortcuts:
                    current_voice = voice_shortcuts[v_key]
            else:
                temp_path = os.path.join(OUTPUT_DIR, f"chunk_{uuid.uuid4().hex}.mp3")
                temp_files.append(temp_path)
                asyncio.run(tts_to_file(part, current_voice, rate, pitch, temp_path))
                segment = AudioSegment.from_file(temp_path)
                combined += segment

        final_path = os.path.join(OUTPUT_DIR, f"audio_{uuid.uuid4().hex}.{export_format}")
        combined.export(final_path, format=export_format)
        return final_path
    finally:
        for f in temp_files:
            if os.path.exists(f):
                os.remove(f)


# ================= SIDEBAR MENU =================
with st.sidebar:
    st.title("🎙️ Audio Studio Pro")
    menu = st.radio(
        "📌 मेन्यू चुनें (Navigation)",
        ["🎧 Audio Generator", "🕒 Audio History", "📖 Guide & Auto-Tags"],
    )
    st.divider()

    st.subheader("🎛️ Voice & Preset Controls")
    preset_choice = st.selectbox("⚡ Quick Voice Preset", list(PRESETS.keys()))
    default_rate = PRESETS[preset_choice]["rate"]
    default_pitch = PRESETS[preset_choice]["pitch"]

    selected_voice_label = st.selectbox("🗣️ Default Voice", list(VOICES.keys()))
    voice_id = VOICES[selected_voice_label]

    rate_val = st.slider("Speech Rate (%)", min_value=-50, max_value=50, value=default_rate, step=5)
    pitch_val = st.slider("Pitch (Hz)", min_value=-30, max_value=30, value=default_pitch, step=2)

    st.divider()
    st.subheader("🤖 Automatic Features")
    auto_pause = st.toggle("Auto-Pause (वाक्यों पर अपने आप पॉज़)", value=True)
    if auto_pause:
        sent_pause = st.slider("Sentence Pause (sec)", 0.2, 2.0, 0.6, 0.1)
        para_pause = st.slider("Paragraph Pause (sec)", 0.5, 4.0, 1.5, 0.5)
    else:
        sent_pause, para_pause = 0.6, 1.5

    export_fmt = st.selectbox("💾 Export Format", ["mp3", "wav"])


# ================= PAGE 1: AUDIO GENERATOR =================
if menu == "🎧 Audio Generator":
    st.header("✍️ Script-to-Audio Generator")

    col_main, col_tools = st.columns([2.2, 1])

    with col_main:
        uploaded_file = st.file_uploader("📄 Upload .txt Script (Optional)", type=["txt"])
        initial_text = ""
        if uploaded_file is not None:
            initial_text = uploaded_file.read().decode("utf-8", errors="ignore")

        script_text = st.text_area(
            "अपनी स्क्रिप्ट लिखें या पेस्ट करें:",
            value=initial_text,
            height=260,
            placeholder="उदाहरण:\n[voice:Madhur] नमस्ते दोस्तों! आज हम एक नई तकनीक के बारे में जानेंगे।\n[voice:Swara] जी हाँ, यह वाकई कमाल का है! [pause 1.5s] चलिए शुरू करते हैं।",
        )

        # आँकड़े (Stats)
        clean_text = re.sub(r"\[.*?\]", "", script_text)
        words = [w for w in clean_text.strip().split() if w]
        word_count = len(words)
        est_minutes = round(word_count / 130, 1) if word_count > 0 else 0.0
        st.caption(f"📊 Words: **{word_count}** | Estimated Duration: **~{est_minutes} min** | Format: **{export_fmt.upper()}**")

        if st.button("🚀 Generate Audio", type="primary", use_container_width=True):
            if not script_text.strip():
                st.warning("कृपया पहले स्क्रिप्ट लिखें या फ़ाइल अपलोड करें।")
            else:
                with st.spinner("ऑटोमैटिक प्रोसेसिंग और ऑडियो जेनरेशन चल रहा है..."):
                    try:
                        output_file = build_audio_with_pauses(
                            script=script_text,
                            default_voice=voice_id,
                            rate=rate_val,
                            pitch=pitch_val,
                            auto_pause_enabled=auto_pause,
                            sentence_pause=sent_pause,
                            para_pause=para_pause,
                            export_format=export_fmt,
                        )
                        st.session_state.history.insert(
                            0,
                            {
                                "voice": selected_voice_label,
                                "rate": rate_val,
                                "pitch": pitch_val,
                                "format": export_fmt,
                                "path": output_file,
                                "preview": clean_text.strip()[:70],
                            },
                        )
                        st.success("✅ ऑडियो तैयार हो गया!")
                        st.audio(output_file, format=f"audio/{export_fmt}")
                        with open(output_file, "rb") as f:
                            st.download_button(
                                label=f"⬇️ Download {export_fmt.upper()}",
                                data=f,
                                file_name=os.path.basename(output_file),
                                mime=f"audio/{export_fmt}",
                            )
                    except Exception as e:
                        st.error(f"Error: {e}")

    with col_tools:
        st.subheader("⚡ Quick Script Helpers")
        st.info(
            "**Auto-Pause चालू है:** आपको हर वाक्य के बाद `[pause]` लिखने की ज़रूरत नहीं है। ऐप पूर्ण विराम (`।`, `.`, `?`, `!`) और पैराग्राफ पर अपने आप पॉज़ जोड़ देगा।"
        )
        with st.expander("🎭 Multi-Voice टैग्स का उपयोग करें"):
            st.markdown(
                """
                एक ही स्क्रिप्ट में अलग-अलग आवाज़ें बदलने के लिए ये टैग लिखें:
                - `[voice:Madhur]` — हिंदी पुरुष
                - `[voice:Swara]` — हिंदी महिला
                - `[voice:Christopher]` — अंग्रेज़ी पुरुष
                - `[voice:Aria]` — अंग्रेज़ी महिला
                """
            )
        with st.expander("⏱️ Custom Pause टैग"):
            st.markdown("कहीं भी अतिरिक्त पॉज़ देने के लिए `[pause 2s]` या `[pause 1.5s]` लिखें।")


# ================= PAGE 2: AUDIO HISTORY =================
elif menu == "🕒 Audio History":
    st.header("🕒 Generated Audio History")

    if st.session_state.history:
        if st.button("🗑️ Clear All History"):
            for item in st.session_state.history:
                if os.path.exists(item["path"]):
                    os.remove(item["path"])
            st.session_state.history = []
            st.rerun()

        for i, item in enumerate(st.session_state.history):
            with st.container(border=True):
                st.write(f"**#{len(st.session_state.history) - i}** — {item['preview']}...")
                st.caption(
                    f"Voice: {item['voice']} | Rate: {item['rate']}% | Pitch: {item['pitch']}Hz | Format: {item['format'].upper()}"
                )
                if os.path.exists(item["path"]):
                    st.audio(item["path"], format=f"audio/{item['format']}")
                    with open(item["path"], "rb") as audio_bytes:
                        st.download_button(
                            label=f"⬇️ Download {item['format'].upper()}",
                            data=audio_bytes,
                            file_name=os.path.basename(item["path"]),
                            mime=f"audio/{item['format']}",
                            key=f"hist_dl_{i}_{os.path.basename(item['path'])}",
                        )
    else:
        st.info("अभी तक कोई ऑडियो जेनरेट नहीं किया गया है।")


# ================= PAGE 3: GUIDE & TAGS =================
elif menu == "📖 Guide & Auto-Tags":
    st.header("📖 ऐप गाइड और ऑटोमैटिक फीचर्स")
    st.markdown(
        """
        ### 1. मेन्यू नेविगेशन (Sidebar Menu)
        * **🎧 Audio Generator:** मुख्य स्क्रीन जहाँ से आप स्क्रिप्ट लिखकर या `.txt` फ़ाइल अपलोड करके ऑडियो बना सकते हैं।
        * **🕒 Audio History:** आपके द्वारा बनाए गए सभी पुराने ऑडियो एक जगह सुरक्षित रहते हैं, जिन्हें आप कभी भी सुन या डाउनलोड कर सकते हैं।

        ### 2. नए ऑटोमैटिक फीचर्स (Automatic Features)
        * **🤖 Auto-Pause (ऑटोमैटिक विराम):** यह फीचर अपने आप वाक्यों (`।`, `.`, `?`, `!`) और पैराग्राफ के बीच प्राकृतिक पॉज़ जोड़ देता है, ताकि आवाज़ रोबोटिक न लगे।
        * **⚡ Quick Voice Presets:** *Storytelling*, *News*, या *Calm* मोड चुनते ही स्पीड और पिच अपने आप सेट हो जाते हैं।
        * **🎭 Multi-Voice Dialogue:** स्क्रिप्ट के बीच में `[voice:Madhur]` और `[voice:Swara]` लिखकर आप दो लोगों के बीच की बातचीत (Podcast/Dialogue) भी तैयार कर सकते हैं।
        * **💾 Multi-Format Export:** आप ऑडियो को **MP3** या हाई-क्वालिटी **WAV** फॉर्मेट में डाउनलोड कर सकते हैं।
        """
    )
