import sys
from unittest.mock import MagicMock

# Python 3.13+ में हटाए गए audioop मॉड्यूल का workaround (pydub के import से ठीक पहले)
sys.modules["audioop"] = MagicMock()
sys.modules["pyaudioop"] = MagicMock()

import asyncio
import os
import re
import uuid
import edge_tts
import streamlit as st
from pydub import AudioSegment
import asyncio
import os
import uuid
import edge_tts
from pydub import AudioSegment

async def _synth_edge_tts(text: str, voice: str, rate_str: str, pitch_str: str, out_mp3: str):
    # rate_str जैसे "-11%" और pitch_str जैसे "+0Hz"
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate_str,
        pitch=pitch_str,
    )
    await communicate.save(out_mp3)

def generate_speech_segment(
    text: str,
    voice: str = "hi-IN-MadhurNeural",
    rate: int = -11,
    pitch: int = 0,
    output_dir: str = "generated_audio",
):
    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("स्क्रिप्ट खाली है।")

    os.makedirs(output_dir, exist_ok=True)
    base_name = f"clip_{uuid.uuid4().hex[:8]}"
    mp3_path = os.path.join(output_dir, f"{base_name}.mp3")
    wav_path = os.path.join(output_dir, f"{base_name}.wav")

    rate_str = f"{rate:+d}%"
    pitch_str = f"{pitch:+d}Hz"

    # Async कॉल को सुरक्षित रूप से चलाना
    asyncio.run(_synth_edge_tts(clean_text, voice, rate_str, pitch_str, mp3_path))

    if not os.path.exists(mp3_path) or os.path.getsize(mp3_path) == 0:
        raise RuntimeError("Edge TTS से ऑडियो फ़ाइल जनरेट नहीं हो सकी।")

    # packages.txt में 'ffmpeg' होने पर pydub इसे सही से पढ़ पाएगा
    audio = AudioSegment.from_file(mp3_path, format="mp3")
    audio.export(wav_path, format="wav")

    # हमेशा ठीक 2 values लौटाएं: (wav_path, mp3_path)
    return wav_path, mp3_path
    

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


def format_rate_or_pitch(val: int, suffix: str) -> str:
    sign = "+" if val >= 0 else ""
    return f"{sign}{val}{suffix}"


def auto_format_script(text: str, sentence_pause: float, para_pause: float) -> str:
    # वाक्य और पैराग्राफ के अंत में हल्का विराम
    text = re.sub(r"\r\n|\r", "\n", text)
    text = re.sub(r"\n{2,}", f"\n[pause {para_pause}s]\n", text)
    text = re.sub(r"([।.!?]+)(\s+)", rf"\1 [pause {sentence_pause}s]\2", text)
    return text.strip()


async def tts_to_file(text: str, voice: str, rate: int, pitch: int, out_path: str) -> None:
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=format_rate_or_pitch(rate, "%"),
        pitch=format_rate_or_pitch(pitch, "Hz"),
    )
    await communicate.save(out_path)


def build_audio_with_pauses(
    script: str,
    voice_short: str = "madhur",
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

    tokens = re.split(r"(\[pause\s*[\d.]+\s*s\]|\[voice:[A-Za-z0-9_-]+\])", formatted_script, flags=re.IGNORECASE)

    combined = AudioSegment.silent(duration=0)
    temp_files = []
    current_voice = VOICES.get(voice_short, VOICES["Madhur (Hindi Male)"])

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

            pause_match = re.fullmatch(r"\[pause\s*([\d.]+)\s*s\]", part, flags=re.IGNORECASE)
            voice_match = re.fullmatch(r"\[voice:([A-Za-z0-9_-]+)\]", part, flags=re.IGNORECASE)

            if pause_match:
                seconds = float(pause_match.group(1))
                combined += AudioSegment.silent(duration=int(seconds * 1000))
            elif voice_match:
                v_key = voice_match.group(1).lower()
                if v_key in voice_shortcuts:
                    current_voice = voice_shortcuts[v_key]
            else:
                temp_path = os.path.join(OUTPUT_DIR, f"tmp_{uuid.uuid4().hex}.mp3")
                temp_files.append(temp_path)
                asyncio.run(tts_to_file(part, current_voice, rate_val, pitch_val, temp_path))
                segment = AudioSegment.from_file(temp_path)
                combined += segment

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
    menu = st.radio(
        "मेनू चुनें (Navigation)",
        ["🎧 Audio Generator", "🕒 Audio History"],
    )
    st.divider()
    st.subheader("🎛️ Voice & Preset Controls")
    preset_choice = st.selectbox("Quick Voice Preset", list(PRESETS.keys()))
    default_rate = PRESETS[preset_choice]["rate"]
    default_pitch = PRESETS[preset_choice]["pitch"]

    selected_voice_label = st.selectbox("Voice चुनें", list(VOICES.keys()))
    selected_voice_id = VOICES[selected_voice_label]

    rate_val = st.slider("Speech Rate (%)", min_value=-50, max_value=50, value=default_rate, step=1)
    pitch_val = st.slider("Pitch (Hz)", min_value=-30, max_value=30, value=default_pitch, step=1)

    st.divider()
    st.subheader("⏸️ Automatic Features")
    auto_pause = st.toggle("Auto-Pause (वाक्यों और पैराग्राफ पर)", value=True)
    if auto_pause:
        sent_pause = st.slider("Sentence Pause (sec)", min_value=0.0, max_value=2.0, value=0.4, step=0.1)
        para_pause = st.slider("Paragraph Pause (sec)", min_value=0.2, max_value=3.0, value=0.8, step=0.1)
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
            initial_text = uploaded_file.read().decode("utf-8", errors="ignore")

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
                            voice_short=selected_voice_label.split()[0].lower(),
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

                        st.success("ऑडियो सफलतापूर्वक तैयार हो गया है!")
                        st.audio(output_file, format=f"audio/{export_fmt}")
                        with open(output_file, "rb") as f:
                            st.download_button(
                                label="⬇️ Download Audio",
                                data=f,
                                file_name=os.path.basename(output_file),
                                mime=f"audio/{export_fmt}",
                                use_container_width=True,
                            )
                    except Exception as e:
                        st.error(f"Error: {e}")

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
            st.markdown("जहाँ अतिरिक्त पॉज़ देंना हो वहाँ `[pause 1.5s]` लिखें।")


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
            st.rerun()

        for idx, item in enumerate(st.session_state.history):
            with st.container(border=True):
                st.write(f"**#{idx + 1} | {item['voice']} | Rate: {item['rate']}% | Pitch: {item['pitch']}Hz**")
                st.caption(f"Preview: {item['preview']}")
                if os.path.exists(item["path"]):
                    st.audio(item["path"])
                    
