"""
Story-to-Audio Studio (Hindi + English, human-style narration)

requirements.txt:
    streamlit
    edge-tts
    pydub
    audioop-lts; python_version >= "3.13"

packages.txt:
    ffmpeg
"""
import asyncio
import os
import random
import re
import uuid

import edge_tts
import streamlit as st
from pydub import AudioSegment
from pydub.effects import compress_dynamic_range, normalize
from pydub.silence import detect_leading_silence

st.set_page_config(page_title="Story-to-Audio Studio", page_icon="🎙️", layout="wide")

OUTPUT_DIR = "generated_audio"
os.makedirs(OUTPUT_DIR, exist_ok=True)

TTS_RATE = 24000  # edge-tts output: 24 kHz mono

if "history" not in st.session_state:
    st.session_state.history = []
if "last_audio" not in st.session_state:
    st.session_state.last_audio = None

# ================= VOICES =================
HINDI_VOICES = {
    "Madhur (Hindi Male)": "hi-IN-MadhurNeural",
    "Swara (Hindi Female)": "hi-IN-SwaraNeural",
}
ENGLISH_VOICES = {
    "Prabhat (Indian English Male)": "en-IN-PrabhatNeural",
    "Neerja (Indian English Female)": "en-IN-NeerjaNeural",
    "Andrew Multilingual (US Male)": "en-US-AndrewMultilingualNeural",
    "Ava Multilingual (US Female)": "en-US-AvaMultilingualNeural",
    "Christopher (US Male)": "en-US-ChristopherNeural",
    "Aria (US Female)": "en-US-AriaNeural",
}
# स्क्रिप्ट के बीच में [voice:Name] से आवाज़ बदलने के लिए
VOICE_TAGS = {
    "madhur": ("hi", "hi-IN-MadhurNeural"),
    "swara": ("hi", "hi-IN-SwaraNeural"),
    "prabhat": ("en", "en-IN-PrabhatNeural"),
    "neerja": ("en", "en-IN-NeerjaNeural"),
    "andrew": ("en", "en-US-AndrewMultilingualNeural"),
    "ava": ("en", "en-US-AvaMultilingualNeural"),
    "christopher": ("en", "en-US-ChristopherNeural"),
    "aria": ("en", "en-US-AriaNeural"),
}

STYLES = {
    "Human Storytelling (सुझावित)": {"rate": -6, "pitch": -2, "expr": 70, "sent": 0.45, "para": 1.0},
    "Suspense / Horror": {"rate": -12, "pitch": -5, "expr": 85, "sent": 0.60, "para": 1.3},
    "Calm Narrator": {"rate": -10, "pitch": -3, "expr": 40, "sent": 0.50, "para": 1.0},
    "News / Explainer": {"rate": 8, "pitch": 1, "expr": 30, "sent": 0.30, "para": 0.7},
    "Custom": {"rate": 0, "pitch": 0, "expr": 50, "sent": 0.40, "para": 0.8},
}

SAMPLE = """आर्यन ने कोई जवाब नहीं दिया।
उसके दिमाग में लगातार वही कमरा घूम रहा था।

उसने इंटरनेट पर लाइब्रेरी के बारे में खोजा।
पुरानी तस्वीरें मिलीं।
इमारत लगभग 80 साल पुरानी थी।
उसने तीसरी मंज़िल का नक्शा डाउनलोड किया।
उसमें दस कमरे थे।
दस।
ग्यारहवाँ कमरा कहीं नहीं था।

आर्यन ने सोचा शायद नक्शा पुराना होगा।
लेकिन तभी उसके फोन पर एक अनजान नंबर से मैसेज आया।
"""

# ================= SCRIPT PARSING =================
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
LATIN = re.compile(r"[A-Za-z]")
TAG_RE = re.compile(r"(\[pause\s*[\d.]+\s*s\]|\[voice:[A-Za-z0-9_-]+\])", re.IGNORECASE)
QUOTE_RE = re.compile(r'(["“][^"”“]*(?:["”]|$))')  # बंद या अधूरा quote, दोनों
SENT_SPLIT = re.compile(r"(?<=[।.!?…])\s+")
CLEAN_RE = re.compile(r"[*_#`~<>\[\]{}]")


def split_language_runs(sentence: str, min_en_words: int):
    """वाक्य को Hindi / English हिस्सों में बाँटता है: [("hi", "..."), ("en", "...")]"""
    words = sentence.split()
    if not words:
        return []
    # पूरा वाक्य सिर्फ़ English हो
    if not DEVANAGARI.search(sentence):
        return [("en" if LATIN.search(sentence) else "hi", sentence)]

    tags = []
    for w in words:
        if DEVANAGARI.search(w):
            tags.append("hi")
        elif LATIN.search(w):
            tags.append("en")
        else:
            tags.append(None)  # अंक / चिह्न: पिछले शब्द की भाषा लेंगे
    last = None
    for i, t in enumerate(tags):
        if t is None:
            tags[i] = last
        else:
            last = t
    first = next((t for t in tags if t), "hi")
    tags = [t or first for t in tags]

    runs = []
    for w, t in zip(words, tags):
        if runs and runs[-1][0] == t:
            runs[-1][1].append(w)
        else:
            runs.append([t, [w]])

    # छोटे English टुकड़े Hindi आवाज़ में ही रहें (आवाज़ बार-बार न कटे)
    for r in runs:
        if r[0] == "en" and len(r[1]) < min_en_words:
            r[0] = "hi"

    merged = []
    for t, ws in runs:
        if merged and merged[-1][0] == t:
            merged[-1][1].extend(ws)
        else:
            merged.append([t, list(ws)])
    return [(t, " ".join(ws)) for t, ws in merged]


def style_sentence(sent: str, is_dialogue: bool, cfg: dict, rng: random.Random):
    """हर वाक्य के भाव के हिसाब से rate / pitch / अतिरिक्त pause तय करता है।"""
    e = cfg["expr"] / 100.0
    core = sent.rstrip(' "”’»)]')
    words = len(sent.split())
    d_rate = d_pitch = 0
    extra_ms = 0

    if core.endswith(("...", "…")):
        d_rate, d_pitch, extra_ms = -8, -3, 350      # सोचती / रुकती हुई आवाज़
    elif core.endswith("?"):
        d_rate, d_pitch, extra_ms = 0, 3, 100        # सवाल: आवाज़ ऊपर
    elif core.endswith("!"):
        d_rate, d_pitch, extra_ms = 5, 4, 50         # जोश

    if words <= 2:                                    # जैसे "दस।" — नाटकीय छोटी लाइन
        d_rate -= 12
        d_pitch -= 3
        extra_ms += 300
    elif words <= 4:
        d_rate -= 5
        extra_ms += 120

    if is_dialogue:
        d_rate += 4
        d_pitch += 2

    # हल्का random बदलाव, ताकि हर वाक्य एक जैसा रोबोटिक न लगे
    d_rate += rng.uniform(-2, 2)
    d_pitch += rng.uniform(-1.5, 1.5)

    rate = max(-50, min(50, cfg["rate"] + round(d_rate * e)))
    pitch = max(-30, min(30, cfg["pitch"] + round(d_pitch * e)))
    return rate, pitch, int(extra_ms * e)


def build_plan(script: str, cfg: dict, rng: random.Random):
    plan = []
    voices = {"hi": cfg["hi_voice"], "en": cfg["en_voice"]}
    para_break = False
    prev_dlg = None
    sent_ms = int(cfg["sent"] * 1000)
    para_ms = max(200, int(cfg["para"] * 1000) - sent_ms)

    text = re.sub(r"\r\n|\r", "\n", script)
    for token in TAG_RE.split(text):
        if not token:
            continue
        stripped = token.strip()
        pm = re.fullmatch(r"\[pause\s*([\d.]+)\s*s\]", stripped, flags=re.IGNORECASE)
        vm = re.fullmatch(r"\[voice:([A-Za-z0-9_-]+)\]", stripped, flags=re.IGNORECASE)
        if pm:
            try:
                plan.append({"kind": "pause", "ms": int(float(pm.group(1)) * 1000)})
            except ValueError:
                pass
            continue
        if vm:
            tag = VOICE_TAGS.get(vm.group(1).lower())
            if tag:
                voices[tag[0]] = tag[1]
            continue

        for line in token.split("\n"):
            line = line.strip()
            if not line:
                para_break = True
                continue
            for seg in QUOTE_RE.split(line):
                seg = seg.strip()
                if not seg:
                    continue
                is_dlg = seg[0] in '"“'
                if is_dlg:
                    seg = seg.strip('"“” ')
                for sent in SENT_SPLIT.split(seg):
                    sent = CLEAN_RE.sub("", sent).strip()
                    if not re.search(r"\w", sent):
                        continue

                    if plan and para_break:
                        plan.append({"kind": "pause", "ms": para_ms})
                    elif plan and prev_dlg is not None and is_dlg != prev_dlg:
                        plan.append({"kind": "pause", "ms": 150})
                    para_break = False
                    prev_dlg = is_dlg

                    rate, pitch, extra = style_sentence(sent, is_dlg, cfg, rng)
                    runs = split_language_runs(sent, cfg["min_en"])
                    for k, (lang, txt) in enumerate(runs):
                        txt = txt.strip('"“”‘’ ')
                        if not re.search(r"\w", txt):
                            continue
                        voice = voices[lang]
                        if is_dlg and lang == "hi" and cfg["dlg_hi_voice"]:
                            voice = cfg["dlg_hi_voice"]
                        if k > 0:
                            plan.append({"kind": "pause", "ms": 40})
                        plan.append(
                            {"kind": "speech", "text": txt, "voice": voice, "rate": rate, "pitch": pitch}
                        )
                    pause = int((sent_ms + extra) * rng.uniform(0.9, 1.1))
                    plan.append({"kind": "pause", "ms": max(0, pause)})
    return plan


# ================= SYNTHESIS =================
async def synth_all(items, progress=None, concurrency=4):
    sem = asyncio.Semaphore(concurrency)
    done = 0

    async def one(it):
        nonlocal done
        async with sem:
            last_err = None
            for attempt in range(3):
                try:
                    comm = edge_tts.Communicate(
                        text=it["text"],
                        voice=it["voice"],
                        rate=f"{it['rate']:+d}%",
                        pitch=f"{it['pitch']:+d}Hz",
                    )
                    await comm.save(it["path"])
                    if os.path.exists(it["path"]) and os.path.getsize(it["path"]) > 0:
                        break
                except Exception as e:  # noqa: BLE001
                    last_err = e
                await asyncio.sleep(0.7 * (attempt + 1))
            else:
                raise RuntimeError(f"आवाज़ नहीं बन सकी: «{it['text'][:40]}» ({last_err})")
        done += 1
        if progress:
            progress(done / len(items))

    await asyncio.gather(*(one(i) for i in items))


def trim_silence(seg: AudioSegment, thresh: float = -45.0, keep_ms: int = 25) -> AudioSegment:
    start = detect_leading_silence(seg, silence_threshold=thresh)
    end = detect_leading_silence(seg.reverse(), silence_threshold=thresh)
    start = max(0, start - keep_ms)
    end = max(0, end - keep_ms)
    trimmed = seg[start: len(seg) - end]
    return trimmed if len(trimmed) > 50 else seg


def to_std(seg: AudioSegment) -> AudioSegment:
    return seg.set_frame_rate(TTS_RATE).set_channels(1).set_sample_width(2)


def generate_story_audio(script: str, cfg: dict, progress=None) -> str:
    rng = random.Random(7)  # हर बार वही "इंसानी" बदलाव, ताकि नतीजा दोहराया जा सके
    plan = build_plan(script, cfg, rng)

    if cfg["preview"]:
        count = 0
        for i, it in enumerate(plan):
            if it["kind"] == "speech":
                count += 1
                if count == 4:
                    plan = plan[: i + 1]
                    break

    speech = [it for it in plan if it["kind"] == "speech"]
    if not speech:
        raise ValueError("स्क्रिप्ट में बोलने लायक कोई टेक्स्ट नहीं मिला।")

    temp_files = []
    for it in speech:
        it["path"] = os.path.join(OUTPUT_DIR, f"tmp_{uuid.uuid4().hex}.mp3")
        temp_files.append(it["path"])

    try:
        asyncio.run(synth_all(speech, progress))

        parts = []
        for it in plan:
            if it["kind"] == "pause":
                parts.append(AudioSegment.silent(duration=it["ms"], frame_rate=TTS_RATE))
            else:
                clip = AudioSegment.from_file(it["path"], format="mp3")
                parts.append(to_std(trim_silence(clip)))

        final = AudioSegment(
            data=b"".join(p.raw_data for p in parts),
            sample_width=2,
            frame_rate=TTS_RATE,
            channels=1,
        )

        if cfg["polish"]:
            final = compress_dynamic_range(final, threshold=-24.0, ratio=3.0, attack=5.0, release=60.0)
            final = normalize(final, headroom=1.0)
        final = final.fade_in(80).fade_out(400)

        out = os.path.join(OUTPUT_DIR, f"story_{uuid.uuid4().hex[:10]}.{cfg['fmt']}")
        final.export(out, format=cfg["fmt"])
        return out
    finally:
        for f in temp_files:
            if os.path.exists(f):
                os.remove(f)


# ================= SIDEBAR =================
with st.sidebar:
    st.title("🎙️ Story Audio Studio")
    menu = st.radio("मेनू", ["🎧 Audio Generator", "🕒 Audio History"])
    st.divider()

    st.subheader("🎭 Narration Style")
    style_name = st.selectbox("Style", list(STYLES.keys()))
    S = STYLES[style_name]
    expr = st.slider("Expressiveness (भाव)", 0, 100, S["expr"], key=f"expr_{style_name}",
                     help="ज़्यादा = सवाल, जोश, रुकावट और छोटी लाइनों में ज़्यादा उतार-चढ़ाव")
    rate_val = st.slider("Base Rate (%)", -50, 50, S["rate"], key=f"rate_{style_name}")
    pitch_val = st.slider("Base Pitch (Hz)", -30, 30, S["pitch"], key=f"pitch_{style_name}")

    st.divider()
    st.subheader("🗣️ Voices")
    hi_label = st.selectbox("Narrator (Hindi) voice", list(HINDI_VOICES.keys()))
    en_label = st.selectbox("English voice", list(ENGLISH_VOICES.keys()))
    dlg_label = st.selectbox("संवाद (quotes वाली लाइनों) की Hindi voice", ["Narrator वाली ही"] + list(HINDI_VOICES.keys()))
    min_en = st.slider("English voice कब बदले (कम से कम शब्द)", 1, 6, 3,
                       help="इससे छोटे English शब्द Hindi आवाज़ में ही बोले जाएँगे, ताकि आवाज़ कटे नहीं")

    st.divider()
    st.subheader("⏸️ Pauses")
    sent_pause = st.slider("Sentence Pause (sec)", 0.0, 2.0, S["sent"], 0.05, key=f"sent_{style_name}")
    para_pause = st.slider("Paragraph Pause (sec)", 0.2, 3.0, S["para"], 0.1, key=f"para_{style_name}")

    st.divider()
    polish = st.toggle("Studio polish (volume बराबर + normalize)", value=True)
    export_fmt = st.selectbox("Export Format", ["mp3", "wav"])


# ================= PAGE 1 =================
if menu == "🎧 Audio Generator":
    st.header("📖 Story-to-Audio Studio")
    col_main, col_tools = st.columns([2.2, 1])

    with col_main:
        uploaded = st.file_uploader("स्क्रिप्ट फ़ाइल (.txt)", type=["txt"])
        initial_text = SAMPLE
        if uploaded is not None:
            initial_text = uploaded.getvalue().decode("utf-8-sig", errors="ignore")

        script_text = st.text_area(
            "अपनी कहानी यहाँ लिखें या पेस्ट करें (Hindi + English दोनों चलेंगे)",
            value=initial_text,
            height=300,
        )
        st.caption(f"{len(script_text)} characters")

        preview_only = st.checkbox("🎧 सिर्फ़ शुरुआती 4 वाक्यों का preview बनाएँ (तेज़)", value=False)

        if st.button("🔊 Generate Audio", type="primary", use_container_width=True):
            if not script_text.strip():
                st.warning("कृपया पहले कोई स्क्रिप्ट लिखें या फ़ाइल अपलोड करें।")
            else:
                cfg = {
                    "hi_voice": HINDI_VOICES[hi_label],
                    "en_voice": ENGLISH_VOICES[en_label],
                    "dlg_hi_voice": None if dlg_label.startswith("Narrator") else HINDI_VOICES[dlg_label],
                    "rate": rate_val,
                    "pitch": pitch_val,
                    "expr": expr,
                    "sent": sent_pause,
                    "para": para_pause,
                    "min_en": min_en,
                    "polish": polish,
                    "fmt": export_fmt,
                    "preview": preview_only,
                }
                bar = st.progress(0.0, text="आवाज़ें बन रही हैं...")
                try:
                    out = generate_story_audio(
                        script_text, cfg, progress=lambda v: bar.progress(min(v, 1.0), text="आवाज़ें बन रही हैं...")
                    )
                    bar.empty()
                    st.session_state.history.insert(0, {
                        "voice": f"{hi_label} + {en_label}",
                        "style": style_name,
                        "format": export_fmt,
                        "path": out,
                        "preview": script_text[:80].replace("\n", " "),
                    })
                    st.session_state.last_audio = {"path": out, "format": export_fmt}
                except Exception as e:  # noqa: BLE001
                    bar.empty()
                    st.session_state.last_audio = None
                    st.error(f"Error: {e}")

        last = st.session_state.last_audio
        if last and os.path.exists(last["path"]):
            st.success("ऑडियो तैयार है!")
            st.audio(last["path"], format=f"audio/{last['format']}")
            with open(last["path"], "rb") as f:
                audio_bytes = f.read()
            st.download_button(
                "⬇️ Download Audio",
                data=audio_bytes,
                file_name=os.path.basename(last["path"]),
                mime=f"audio/{last['format']}",
                use_container_width=True,
            )

    with col_tools:
        st.subheader("⚡ ये अपने-आप होता है")
        st.markdown(
            """
            - **Hindi + English** अपने-आप पहचान कर सही आवाज़
            - **संवाद** (`"..."` में लिखी लाइनें) थोड़ी अलग लय में
            - **सवाल (?)** पर आवाज़ ऊपर, **(!)** पर जोश
            - **"..."** पर धीमी, रुकती आवाज़
            - **"दस।"** जैसी छोटी लाइन नाटकीय अंदाज़ में
            - हर वाक्य में हल्का प्राकृतिक बदलाव
            """
        )
        with st.expander("🏷️ Custom टैग"):
            st.markdown(
                """
                - `[pause 1.5s]` — अतिरिक्त ठहराव
                - `[voice:Swara]`, `[voice:Madhur]` — Hindi आवाज़ बदलें
                - `[voice:Neerja]`, `[voice:Prabhat]`, `[voice:Aria]`, `[voice:Christopher]` — English आवाज़ बदलें
                """
            )


# ================= PAGE 2 =================
else:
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
                st.write(f"**#{idx + 1} | {item['style']} | {item['voice']}**")
                st.caption(f"Preview: {item['preview']}")
                if os.path.exists(item["path"]):
                    st.audio(item["path"])
