import asyncio
import os
import re
import uuid

import edge_tts
import streamlit as st
from pydub import AudioSegment

# NOTE: audioop wala MagicMock workaround hata diya gaya hai (wo audio ko corrupt/crash karta tha).
# Python 3.13+ ke liye requirements.txt me ye line rakhein:
#     audioop-lts; python_version >= "3.13"
# aur packages.txt me:
#     ffmpeg

st.set_page_config(page_title="Script-to-Audio Studio Pro", page_icon="🎙️", layout="wide")

OUTPUT_DIR = "generated_audio"
os.makedirs(OUTPUT_DIR, exist_ok=True)

if "history" not in st.session_state:
    st.session_state.history = []
if "last_audio" not in st.session_state:
    st.session_state.last_audio = None

VOICES = {
    "Madhur (Hindi Male)": "hi-IN-MadhurNeural",
    "Swara (Hindi Female)": "hi-IN-SwaraNeural",
    "Christopher (English Male)": "en-US-ChristopherNeural",
    "Aria (English Female)": "en-US-AriaNeural",
}

VOICE_SHORTCUTS = {
    "madhur": "hi-IN-MadhurNeural",
    "swara": "hi-IN-SwaraNeural",
    "christopher": "en-US-ChristopherNeural",
    "aria": "en-US-AriaNeural",
}

PRESETS = {
    "Custom (मैनुअल सेटिंग)": {"rate": 0, "pitch": 0},
    "Storytelling (कहानी / धीमी और गहरी आवाज़)": {"rate": -10, "pitch": -4},
    "News / Explainer (तेज़ और स्पष्ट)": {"rate": 10, "pitch": 2},
    "Energetic / Promo (जोशीली आवाज़)": {"rate": 15, "pitch": 6},
    "Calm / Meditation (शांत आवाज़)": {"rate": -20, "pitch": -6},
}

# edge-tts ka output: 24 kHz mono
TTS_FRAME_RATE = 24000


def format_signed(val: int, suffix: str) -> str:
    return f"{val:+d}{suffix}"


def auto_format_script(text: str, sentence_pause: float, para_pause: float) -> str:
    text = re.sub(r"\r\n|\r", "\n", text)
    # पहले वाक्य के अंत पर pause (सिर्फ space/tab के साथ, ताकि 3.5 जैसे अंक न टूटें)
    text = re.sub(r"([।.!?]+)[ \t]+", rf"\1 [pause {sentence_pause}s] ", text)
    # फिर पैराग्राफ (खाली लाइन) पर pause
    text = re.sub(r"[ \t]*\n[ \t]*\n\s*", f" [pause {para_pause}s]\n", text)
    return text.strip()


async def tts_to_file(text: str, voice: str, rate: int, pitch: int, out_path: str) -> None:
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=format_signed(rate, "%"),
        pitch=format_signed(pitch, "Hz"),
    )
    await communicate.save(out_path)


def build_audio_with_pauses(
    script: str,
    voice_id: str,
    rate_val: int = 0,
    pitch_val: int = 0,
    sentence_pause: float = 0.4,
    para_pause: float = 0.8,
    export_format: str = "mp3",
    auto_pause_enabled: bool = True,
) -> str:
    formatted_script = (
        auto_format_script(script, sentence_pause, para_pause)
        if auto_pause_enabled
        else script
    )

    tokens = re.split(
        r"(\[pause\s*[\d.]+\s*s\]|\[voice:[A-Za-z0-9_-]+\])",
        formatted_script,
        flags=re.IGNORECASE,
    )

    combined = None
    temp_files = []
    current_voice = voice_id  # sidebar me chuni hui voice se shuru

    def add(seg):
        nonlocal combined
        combined = seg if combined is None else combined + seg

    try:
        for token in tokens:
            part = token.strip()
            if not part:
                continue

            pause_match = re.fullmatch(r"\[pause\s*([\d.]+)\s*s\]", part, flags=re.IGNORECASE)
            voice_match = re.fullmatch(r"\[voice:([A-Za-z0-9_-]+)\]", part, flags=re.IGNORECASE)

            if pause_match:
                try:
                    seconds = float(pause_match.group(1))
                except ValueError:
                    continue
                add(AudioSegment.silent(duration=int(seconds * 1000), frame_rate=TTS_FRAME_RATE))
            elif voice_match:
                v_key = voice_match.group(1).lower()
                if v_key in VOICE_SHORTCUTS:
                    current_voice = VOICE_SHORTCUTS[v_key]
            else:
                # सिर्फ़ चिह्न (जैसे "...") हों तो edge-tts error देता है, इसलिए skip
                if not re.search(r"\w", part):
                    continue
                temp_path = os.path.join(OUTPUT_DIR, f"tmp_{uuid.uuid4().hex}.mp3")
                temp_files.append(temp_path)
                asyncio.run(tts_to_file(part, current_voice, rate_val, pitch_val, temp_path))
                if not os.path.exists(temp_path) or os.path.getsize(temp_path) == 0:
                    raise RuntimeError("Edge TTS से ऑडियो फ़ाइल जनरेट नहीं हो सकी।")
                add(AudioSegment.from_file(temp_path, format="mp3"))

        if combined is None:
            raise ValueError("स्क्रिप्ट में बोलने लायक कोई टेक्स्ट नहीं मिला।")

        final_path = os.path.join(OUTPUT_DIR, f"output_{uuid.uuid4().hex}.{export_format}")
        combined.export(final_path, format=export_format)
        return final_path
    finally:
        for f in temp_files:
            if os.path.exists(f):
                os.remove(f)


# ================= SIDEBAR MENU =================
with st.sidebar:
    st.title("🎙️ Audio Studio Pro")
    menu = st.radio("मेनू चुनें (Navigation)", ["🎧 Audio Generator", "🕒 Audio History"])
    st.divider()
    st.subheader("🎛️ Voice & Preset Controls")
    preset_choice = st.selectbox("Quick Voice Preset", list(PRESETS.keys()))
    default_rate = PRESETS[preset_choice]["rate"]
    default_pitch = PRESETS[preset_choice]["pitch"]

    selected_voice_label = st.selectbox("Voice चुनें", list(VOICES.keys()))
    selected_voice_id = VOICES[selected_voice_label]

    # key में preset जोड़ा, ताकि preset बदलने पर slider सच में अपडेट हो
    rate_val = st.slider(
        "Speech Rate (%)", min_value=-50, max_value=50,
        value=default_rate, step=1, key=f"rate_{preset_choice}",
    )
    pitch_val = st.slider(
        "Pitch (Hz)", min_value=-30, max_value=30,
        value=default_pitch, step=1, key=f"pitch_{preset_choice}",
    )

    st.divider()
    st.subheader("⏸️ Automatic Features")
    auto_pause = st.toggle("Auto-Pause (वाक्यों और पैराग्राफ पर)", value=True)
    if auto_pause:
        sent_pause = st.slider("Sentence Pause (sec)", 0.0, 2.0, 0.4, 0.1)
        para_pause = st.slider("Paragraph Pause (sec)", 0.2, 3.0, 0.8, 0.1)
    else:
        sent_pause, para_pause = 0.4, 0.8

    export_fmt = st.selectbox("Export Format", ["mp3", "wav"])


# ================= PAGE 1: AUDIO GENERATOR =================
if menu == "🎧 Audio Generator":
    st.header("🎙️ Script-to-Audio Studio Pro")
    col_main, col_tools = st.columns([2.2, 1])

    with col_main:
        uploaded_file = st.file_uploader("स्क्रिप्ट फ़ाइल अपलोड करें (.txt)", type=["txt"])
        initial_text = ""
        if uploaded_file is not None:
            # read() की जगह getvalue(): हर rerun पर पूरा टेक्स्ट मिलता है
            initial_text = uploaded_file.getvalue().decode("utf-8", errors="ignore")

        script_text = st.text_area(
            "यहाँ अपनी स्क्रिप्ट लिखें या पेस्ट करें",
            value=initial_text,
            height=260,
            placeholder="अपनी स्क्रिप्ट यहाँ लिखें...",
        )

        if st.button("🔊 Generate Audio", type="primary", use_container_width=True):
            if not script_text.strip():
                st.warning("कृपया पहले कोई स्क्रिप्ट लिखें या फ़ाइल अपलोड करें।")
            else:
                with st.spinner("ऑडियो तैयार हो रहा है..."):
                    try:
                        output_file = build_audio_with_pauses(
                            script=script_text,
                            voice_id=selected_voice_id,
                            rate_val=rate_val,
                            pitch_val=pitch_val,
                            sentence_pause=sent_pause,
                            para_pause=para_pause,
                            export_format=export_fmt,
                            auto_pause_enabled=auto_pause,
                        )
                        st.session_state.history.insert(
                            0,
                            {
                                "voice": selected_voice_label,
                                "rate": rate_val,
                                "pitch": pitch_val,
                                "format": export_fmt,
                                "path": output_file,
                                "preview": script_text[:80].replace("\n", " "),
                            },
                        )
                        st.session_state.last_audio = {"path": output_file, "format": export_fmt}
                    except Exception as e:
                        st.session_state.last_audio = None
                        st.error(f"Error: {e}")

        # नतीजा button के बाहर दिखाते हैं, ताकि Download दबाने पर गायब न हो
        last = st.session_state.last_audio
        if last and os.path.exists(last["path"]):
            st.success("ऑडियो सफलतापूर्वक तैयार हो गया है!")
            st.audio(last["path"], format=f"audio/{last['format']}")
            with open(last["path"], "rb") as f:
                audio_bytes = f.read()
            st.download_button(
                label="⬇️ Download Audio",
                data=audio_bytes,
                file_name=os.path.basename(last["path"]),
                mime=f"audio/{last['format']}",
                use_container_width=True,
            )

    with col_tools:
        st.subheader("⚡ Quick Script Helpers")
        st.info("Auto-Pause चालू है। आप कस्टम टैग भी इस्तेमाल कर सकते हैं।")

        with st.expander("🎭 Multi-Voice टैग का उपयोग"):
            st.markdown(
                """
                स्क्रिप्ट के बीच में अलग-अलग आवाज़ बदलने के लिए:
                - `[voice:Madhur]` — हिंदी पुरुष
                - `[voice:Swara]` — हिंदी महिला
                - `[voice:Christopher]` — अंग्रेज़ी पुरुष
                - `[voice:Aria]` — अंग्रेज़ी महिला
                """
            )

        with st.expander("⏱️ Custom Pause टैग"):
            st.markdown("जहाँ अतिरिक्त पॉज़ देना हो वहाँ `[pause 1.5s]` लिखें।")


# ================= PAGE 2: AUDIO HISTORY =================
elif menu == "🕒 Audio History":
    st.header("🕒 Generated Audio History")
    if not st.session_state.history:
        st.info("अभी तक कोई ऑडियो जनरेट नहीं किया गया है।")
    else:
        if st.button("🗑️ Clear All History"):
            for item in st.session_state.history:
                if os.path.exists(item["path"]):
                    os.remove(item["path"])
            st.session_state.history = []
            st.session_state.last_audio = None
            st.rerun()

        for idx, item in enumerate(st.session_state.history):
            with st.container(border=True):
                st.write(f"**#{idx + 1} | {item['voice']} | Rate: {item['rate']}% | Pitch: {item['pitch']}Hz**")
                st.caption(f"Preview: {item['preview']}")
                if os.path.exists(item["path"]):
                    st.audio(item["path"])
                
