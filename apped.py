"""
Shadow Voice Studio — Hindi + English suspense narration, 12 characters, audio edit studio.

requirements.txt:
    streamlit
    edge-tts
    pydub
    audioop-lts; python_version >= "3.13"

packages.txt:
    ffmpeg

.streamlit/config.toml  (dark theme, file bhi saath me di gayi hai)
"""
import asyncio
import html
import io
import os
import random
import re
import uuid

import edge_tts
import streamlit as st
from pydub import AudioSegment
from pydub.effects import compress_dynamic_range, normalize
from pydub.silence import detect_leading_silence

st.set_page_config(page_title="Shadow Voice Studio", page_icon="🎙️", layout="wide")

OUTPUT_DIR = "generated_audio"
os.makedirs(OUTPUT_DIR, exist_ok=True)
TTS_RATE = 24000  # edge-tts output: 24 kHz mono

for _k, _v in {"history": [], "last_audio": None, "edit_out": None}.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v

# =====================================================================
#                           HTML + CSS THEME
# =====================================================================
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Cinzel:wght@600;800&family=Noto+Sans+Devanagari:wght@400;600;700&display=swap');
:root{--bg:#0b0a10;--card:#15131d;--line:#2a2535;--accent:#e5484d;--gold:#d9a441;--text:#ece8f2;--muted:#8d86a0;}
.stApp{
  background:
    radial-gradient(1100px 560px at 15% -10%, #2c0f1b 0%, transparent 60%),
    radial-gradient(900px 480px at 100% 0%, #1a1432 0%, transparent 55%),
    var(--bg);
  color:var(--text);
  font-family:'Noto Sans Devanagari',system-ui,sans-serif;
}
[data-testid="stHeader"]{background:transparent;}
.block-container{padding-top:1.4rem;max-width:1100px;}
h1,h2,h3{font-family:'Cinzel','Noto Sans Devanagari',serif;letter-spacing:.5px;}

/* ---------- hero ---------- */
.hero{
  border:1px solid var(--line);border-radius:20px;padding:22px 20px;margin-bottom:14px;
  background:linear-gradient(135deg,rgba(229,72,77,.12),rgba(217,164,65,.06) 60%,transparent);
  position:relative;overflow:hidden;
}
.hero:after{
  content:"";position:absolute;right:-40px;top:-40px;width:180px;height:180px;border-radius:50%;
  background:radial-gradient(circle,rgba(229,72,77,.35),transparent 65%);
}
.hero h1{margin:0;font-size:1.7rem;font-weight:800;color:#fff;}
.hero p{margin:.35rem 0 0;color:var(--muted);font-size:.95rem;}
.badge{display:inline-block;margin:10px 6px 0 0;padding:3px 10px;border-radius:999px;
  border:1px solid var(--line);color:var(--gold);font-size:.75rem;background:#100e17;}

/* ---------- character cards ---------- */
.char-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:10px 0 16px;}
.char{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;transition:.2s;}
.char .ic{font-size:1.4rem;}
.char .nm{font-weight:700;font-size:.9rem;color:#fff;margin-top:2px;}
.char .tg{font-size:.72rem;color:var(--muted);margin-top:2px;line-height:1.25;}
.char.active{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent),0 10px 28px rgba(229,72,77,.2);}
.big-char{border:1px solid var(--accent);border-radius:18px;padding:16px;margin:6px 0 12px;
  background:linear-gradient(160deg,#1c1019,#120f19);}
.big-char .t{font-family:'Cinzel',serif;font-size:1.25rem;font-weight:800;color:#fff;}
.big-char .d{color:var(--muted);font-size:.85rem;margin:2px 0 8px;}
.chip{display:inline-block;margin:3px 5px 0 0;padding:3px 9px;border-radius:8px;background:#201c2b;
  border:1px solid var(--line);font-size:.74rem;color:var(--text);}
.chip b{color:var(--gold);}

/* ---------- waveform ---------- */
.wave{background:#0f0d16;border:1px solid var(--line);border-radius:14px;padding:8px;margin:6px 0 4px;}
.wave svg{width:100%;height:86px;display:block;}
.wave rect.on{fill:var(--accent);}
.wave rect.off{fill:#3a3446;}
.wave-info{display:flex;justify-content:space-between;color:var(--muted);font-size:.78rem;margin-bottom:8px;}

/* ---------- widgets ---------- */
.stButton>button,.stDownloadButton>button{
  border-radius:12px;border:1px solid #7a1c20;font-weight:700;color:#fff;
  background:linear-gradient(135deg,#a8242a,#e5484d);
}
.stButton>button:hover,.stDownloadButton>button:hover{filter:brightness(1.12);border-color:var(--gold);color:#fff;}
.stTabs [data-baseweb="tab-list"]{gap:6px;}
.stTabs [data-baseweb="tab"]{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 14px;}
.stTabs [aria-selected="true"]{border-color:var(--accent);color:#fff;}
textarea{font-family:'Noto Sans Devanagari',system-ui,sans-serif !important;line-height:1.6 !important;}
[data-testid="stExpander"]{border:1px solid var(--line);border-radius:14px;background:rgba(21,19,29,.6);}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

st.markdown(
    """
<div class="hero">
  <h1>🎙️ Shadow Voice Studio</h1>
  <p>रहस्य, डर और सस्पेंस की कहानियों के लिए — हिंदी + English दोनों में इंसानी अंदाज़ की आवाज़।</p>
  <span class="badge">12 Characters</span><span class="badge">Hindi + English</span>
  <span class="badge">Edit Studio</span><span class="badge">Cut • Speed • Pitch • Echo</span>
</div>
""",
    unsafe_allow_html=True,
)

# =====================================================================
#                              CHARACTERS
# =====================================================================
# fx keys: semi (pitch semitones), echo, reverb (0-1), bass (dB), lowpass (Hz, 0=off), trem (0-1), radio (bool)
CHARACTERS = {
    "Dark Sand Narrator": dict(
        icon="🏜️", tag="रेगिस्तान और सस्पेंस की कहानियाँ",
        hi="hi-IN-MadhurNeural", en="en-IN-PrabhatNeural",
        rate=-8, pitch=-3, expr=70, sent=0.50, para=1.10,
        fx=dict(semi=-1, echo=0.10, reverb=0.10, bass=3)),
    "Nightfall Whisper": dict(
        icon="🌙", tag="रात का डरावना माहौल, धीमी फुसफुसाहट",
        hi="hi-IN-SwaraNeural", en="en-IN-NeerjaNeural",
        rate=-16, pitch=-6, expr=60, sent=0.65, para=1.30,
        fx=dict(reverb=0.30, lowpass=6000)),
    "Shadow Storyteller": dict(
        icon="🕯️", tag="रहस्यमयी और गहरी आवाज़",
        hi="hi-IN-MadhurNeural", en="en-US-AndrewMultilingualNeural",
        rate=-10, pitch=-5, expr=75, sent=0.50, para=1.10,
        fx=dict(semi=-1, bass=4, reverb=0.15)),
    "Midnight Echo": dict(
        icon="🔔", tag="गहरी, भारी और नाटकीय टोन",
        hi="hi-IN-MadhurNeural", en="en-IN-PrabhatNeural",
        rate=-12, pitch=-8, expr=80, sent=0.60, para=1.20,
        fx=dict(semi=-2, echo=0.45, reverb=0.25, bass=6)),
    "Deep Horror": dict(
        icon="💀", tag="भारी, डरावनी, हॉरर टोन",
        hi="hi-IN-MadhurNeural", en="en-US-AndrewMultilingualNeural",
        rate=-14, pitch=-10, expr=85, sent=0.70, para=1.40,
        fx=dict(semi=-3, bass=7, trem=0.15, reverb=0.20, lowpass=5000)),
    "Dark Suspense": dict(
        icon="🎭", tag="तेज़ धड़कन वाला सस्पेंस",
        hi="hi-IN-MadhurNeural", en="en-US-ChristopherNeural",
        rate=-6, pitch=-4, expr=90, sent=0.45, para=1.00,
        fx=dict(bass=3, reverb=0.10)),
    "Night Voice": dict(
        icon="🌃", tag="शांत और रहस्यमयी रात की आवाज़",
        hi="hi-IN-SwaraNeural", en="en-US-AriaNeural",
        rate=-10, pitch=-3, expr=55, sent=0.55, para=1.10,
        fx=dict(reverb=0.15, bass=2)),
    "Dread Tone": dict(
        icon="😨", tag="डर और घबराहट की काँपती आवाज़",
        hi="hi-IN-MadhurNeural", en="en-IN-PrabhatNeural",
        rate=-18, pitch=-9, expr=90, sent=0.75, para=1.40,
        fx=dict(semi=-2, trem=0.35, echo=0.25, lowpass=4000)),
    "Crimson Oracle": dict(
        icon="🔮", tag="भविष्यवक्ता जैसी रहस्यमयी महिला आवाज़",
        hi="hi-IN-SwaraNeural", en="en-IN-NeerjaNeural",
        rate=-8, pitch=-2, expr=75, sent=0.50, para=1.10,
        fx=dict(semi=-1, reverb=0.35, echo=0.15)),
    "Haunted Lullaby": dict(
        icon="🧸", tag="भूतिया लोरी जैसी धीमी, डरावनी आवाज़",
        hi="hi-IN-SwaraNeural", en="en-US-AvaMultilingualNeural",
        rate=-20, pitch=2, expr=70, sent=0.80, para=1.50,
        fx=dict(reverb=0.45, echo=0.20, trem=0.10)),
    "Cold Detective": dict(
        icon="🕵️", tag="ठंडी, सधी हुई जासूसी कहानी की आवाज़",
        hi="hi-IN-MadhurNeural", en="en-US-ChristopherNeural",
        rate=0, pitch=-2, expr=55, sent=0.40, para=0.90,
        fx=dict(bass=2, lowpass=7000)),
    "Ghost Broadcaster": dict(
        icon="📻", tag="पुराने रेडियो से आती भूतिया ख़बर",
        hi="hi-IN-MadhurNeural", en="en-IN-PrabhatNeural",
        rate=2, pitch=0, expr=50, sent=0.40, para=0.90,
        fx=dict(radio=True, echo=0.15, trem=0.10)),
}

LANG_MODES = {
    "Auto (Hindi + English मिला हुआ)": None,
    "सब कुछ Hindi voice में": "hi",
    "सब कुछ English voice में": "en",
}

VOICE_TAGS = {
    "madhur": ("hi", "hi-IN-MadhurNeural"), "swara": ("hi", "hi-IN-SwaraNeural"),
    "prabhat": ("en", "en-IN-PrabhatNeural"), "neerja": ("en", "en-IN-NeerjaNeural"),
    "andrew": ("en", "en-US-AndrewMultilingualNeural"), "ava": ("en", "en-US-AvaMultilingualNeural"),
    "christopher": ("en", "en-US-ChristopherNeural"), "aria": ("en", "en-US-AriaNeural"),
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


def short_voice(voice_id: str) -> str:
    return voice_id.split("-")[-1].replace("Neural", "")


def fx_summary(fx: dict) -> str:
    names = {"semi": "Pitch", "echo": "Echo", "reverb": "Reverb", "bass": "Bass",
             "lowpass": "Muffled", "trem": "Tremble", "radio": "Radio"}
    parts = [names[k] for k, v in fx.items() if v]
    return " • ".join(parts) if parts else "Clean"


def char_card(name: str, c: dict, active: bool) -> str:
    cls = "char active" if active else "char"
    return (
        f'<div class="{cls}"><div class="ic">{c["icon"]}</div>'
        f'<div class="nm">{html.escape(name)}</div>'
        f'<div class="tg">{html.escape(c["tag"])}</div></div>'
    )


# =====================================================================
#                         SCRIPT PARSING / STYLE
# =====================================================================
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
LATIN = re.compile(r"[A-Za-z]")
TAG_RE = re.compile(r"(\[pause\s*[\d.]+\s*s\]|\[voice:[A-Za-z0-9_-]+\])", re.IGNORECASE)
QUOTE_RE = re.compile(r'(["“][^"”“]*(?:["”]|$))')
SENT_SPLIT = re.compile(r"(?<=[।.!?…])\s+")
CLEAN_RE = re.compile(r"[*_#`~<>\[\]{}]")


def split_language_runs(sentence: str, min_en_words: int):
    words = sentence.split()
    if not words:
        return []
    if not DEVANAGARI.search(sentence):
        return [("en" if LATIN.search(sentence) else "hi", sentence)]

    tags = []
    for w in words:
        if DEVANAGARI.search(w):
            tags.append("hi")
        elif LATIN.search(w):
            tags.append("en")
        else:
            tags.append(None)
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
    e = cfg["expr"] / 100.0
    core = sent.rstrip(' "”’»)]')
    words = len(sent.split())
    d_rate = d_pitch = 0
    extra_ms = 0
    if core.endswith(("...", "…")):
        d_rate, d_pitch, extra_ms = -8, -3, 350
    elif core.endswith("?"):
        d_rate, d_pitch, extra_ms = 0, 3, 100
    elif core.endswith("!"):
        d_rate, d_pitch, extra_ms = 5, 4, 50
    if words <= 2:
        d_rate -= 12
        d_pitch -= 3
        extra_ms += 300
    elif words <= 4:
        d_rate -= 5
        extra_ms += 120
    if is_dialogue:
        d_rate += 4
        d_pitch += 2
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
    forced = cfg.get("lang_mode")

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
                    runs = [(forced, sent)] if forced else split_language_runs(sent, cfg["min_en"])
                    for k, (lang, txt) in enumerate(runs):
                        txt = txt.strip('"“”‘’ ')
                        if not re.search(r"\w", txt):
                            continue
                        if k > 0:
                            plan.append({"kind": "pause", "ms": 40})
                        plan.append({"kind": "speech", "text": txt, "voice": voices[lang],
                                     "rate": rate, "pitch": pitch})
                    pause = int((sent_ms + extra) * rng.uniform(0.9, 1.1))
                    plan.append({"kind": "pause", "ms": max(0, pause)})
    return plan


# =====================================================================
#                      SYNTHESIS + FFMPEG EFFECTS
# =====================================================================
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
                        text=it["text"], voice=it["voice"],
                        rate=f"{it['rate']:+d}%", pitch=f"{it['pitch']:+d}Hz",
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


def export_to(seg: AudioSegment, path: str, fmt: str) -> None:
    f = seg.export(path, format=fmt)
    f.close()


def build_filter(p: dict, sr: int) -> str:
    """ffmpeg -af filter string: pitch, speed, tone, tremble, echo, reverb."""
    f = []
    semi = p.get("semi", 0) or 0
    if semi:
        r = 2 ** (semi / 12)
        f += [f"asetrate={int(sr * r)}", f"aresample={sr}", f"atempo={1 / r:.5f}"]
    sp = p.get("speed", 1.0) or 1.0
    if abs(sp - 1.0) > 0.01:
        f.append(f"atempo={sp:.3f}")
    if p.get("radio"):
        f += ["highpass=f=400", "lowpass=f=3200"]
    elif p.get("lowpass"):
        f.append(f"lowpass=f={int(p['lowpass'])}")
    if p.get("bass"):
        f.append(f"bass=g={p['bass']}")
    trem = p.get("trem", 0) or 0
    if trem > 0:
        f.append(f"tremolo=f=5:d={min(0.9, trem * 0.8):.2f}")
    echo = p.get("echo", 0) or 0
    rev = p.get("reverb", 0) or 0
    if echo > 0 or rev > 0:
        f.append("volume=0.75")  # clipping से बचाव
    if echo > 0:
        f.append(f"aecho=0.8:0.85:{int(150 + echo * 350)}:{0.15 + echo * 0.4:.2f}")
    if rev > 0:
        f.append(
            "aecho=0.8:0.88:40|75|120|170:"
            f"{0.12 + rev * 0.30:.2f}|{0.10 + rev * 0.25:.2f}|{0.08 + rev * 0.20:.2f}|{0.06 + rev * 0.15:.2f}"
        )
    return ",".join(f)


def run_filter(seg: AudioSegment, filt: str) -> AudioSegment:
    out = os.path.join(OUTPUT_DIR, f"fx_{uuid.uuid4().hex}.wav")
    try:
        fh = seg.export(out, format="wav", parameters=["-af", filt])
        fh.close()
        return AudioSegment.from_wav(out)
    finally:
        if os.path.exists(out):
            os.remove(out)


def generate_story_audio(script: str, cfg: dict, progress=None) -> str:
    rng = random.Random(7)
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
     
