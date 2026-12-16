"""
Story-to-Audio Studio v2
 - 20 characters (सब Hindi + English दोनों बोलते हैं)
 - Human-style narration
 - Audio Editor (cut, slow/fast, pitch, volume, fade, echo, join ...)

requirements.txt:
    streamlit
    edge-tts
    pydub
    audioop-lts; python_version >= "3.13"

packages.txt:
    ffmpeg
"""
import asyncio
import io
import os
import random
import re
import subprocess
import uuid

import edge_tts
import streamlit as st
from pydub import AudioSegment
from pydub.effects import compress_dynamic_range, normalize
from pydub.silence import detect_leading_silence, detect_nonsilent
from pydub.utils import which

st.set_page_config(page_title="Story-to-Audio Studio", page_icon="🎙️", layout="wide")

OUTPUT_DIR = "generated_audio"
os.makedirs(OUTPUT_DIR, exist_ok=True)

TTS_RATE = 24000  # edge-tts output: 24 kHz mono

for key, default in (("history", []), ("last_audio", None), ("last_edit", None)):
    if key not in st.session_state:
        st.session_state[key] = default

# ================= VOICES =================
HINDI_VOICES = {
    "Madhur (Hindi Male)": "hi-IN-MadhurNeural",
    "Swara (Hindi Female)": "hi-IN-SwaraNeural",
}
ENGLISH_VOICES = {
    "Prabhat (Indian English Male)": "en-IN-PrabhatNeural",
    "Neerja (Indian English Female)": "en-IN-NeerjaNeural",
    "Ryan (UK Male)": "en-GB-RyanNeural",
    "Sonia (UK Female)": "en-GB-SoniaNeural",
    "Guy (US Male)": "en-US-GuyNeural",
    "Davis (US Male)": "en-US-DavisNeural",
    "Jason (US Male)": "en-US-JasonNeural",
    "Christopher (US Male)": "en-US-ChristopherNeural",
    "Jenny (US Female)": "en-US-JennyNeural",
    "Aria (US Female)": "en-US-AriaNeural",
}
VOICE_TAGS = {  # स्क्रिप्ट में [voice:Name]
    "madhur": ("hi", "hi-IN-MadhurNeural"),
    "swara": ("hi", "hi-IN-SwaraNeural"),
    "prabhat": ("en", "en-IN-PrabhatNeural"),
    "neerja": ("en", "en-IN-NeerjaNeural"),
    "ryan": ("en", "en-GB-RyanNeural"),
    "sonia": ("en", "en-GB-SoniaNeural"),
    "guy": ("en", "en-US-GuyNeural"),
    "davis": ("en", "en-US-DavisNeural"),
    "jason": ("en", "en-US-JasonNeural"),
    "christopher": ("en", "en-US-ChristopherNeural"),
    "jenny": ("en", "en-US-JennyNeural"),
    "aria": ("en", "en-US-AriaNeural"),
}

MADHUR, SWARA = "hi-IN-MadhurNeural", "hi-IN-SwaraNeural"

# ================= CHARACTERS =================
# fx: semi = pitch (semitones), hp/lp = high/low-pass (Hz), echo = ffmpeg aecho, gain_db = volume
CHARACTERS = {
    "🏜️ Dark Sand Narrator": {
        "desc": "रेगिस्तान और सस्पेंस की कहानियाँ: गहरी, धीमी, हल्की गूँज",
        "hi": MADHUR, "en": "en-IN-PrabhatNeural",
        "rate": -12, "pitch": -8, "expr": 75, "sent": 0.60, "para": 1.2,
        "fx": {"semi": -1, "hp": 70, "lp": 6500, "echo": "0.8:0.75:90:0.22"},
    },
    "🌙 Nightfall Whisper": {
        "desc": "रात का डर: बहुत धीमी, दबी हुई आवाज़ (असली whisper नहीं, उसका अंदाज़)",
        "hi": SWARA, "en": "en-IN-NeerjaNeural",
        "rate": -20, "pitch": -8, "expr": 60, "sent": 0.70, "para": 1.4,
        "fx": {"hp": 120, "lp": 5200, "gain_db": -4, "echo": "0.8:0.8:50:0.2"},
    },
    "👤 Shadow Storyteller": {
        "desc": "रहस्यमयी और गहरी आवाज़",
        "hi": MADHUR, "en": "en-GB-RyanNeural",
        "rate": -9, "pitch": -10, "expr": 80, "sent": 0.55, "para": 1.1,
        "fx": {"semi": -1.5, "hp": 60, "echo": "0.8:0.8:60:0.18"},
    },
    "🕛 Midnight Echo": {
        "desc": "गहरी, भारी, नाटकीय टोन और लंबी गूँज",
        "hi": MADHUR, "en": "en-US-DavisNeural",
        "rate": -14, "pitch": -12, "expr": 75, "sent": 0.70, "para": 1.4,
        "fx": {"semi": -2, "echo": "0.8:0.88:350|700:0.4|0.25"},
    },
    "💀 Deep Horror": {
        "desc": "बहुत गहरी, डरावनी आवाज़",
        "hi": MADHUR, "en": "en-US-GuyNeural",
        "rate": -18, "pitch": -18, "expr": 90, "sent": 0.75, "para": 1.5,
        "fx": {"semi": -3, "lp": 5500, "echo": "0.8:0.85:120:0.3"},
    },
    "🕯️ Dark Suspense": {
        "desc": "सस्पेंस थ्रिलर के लिए धीमी, तनाव भरी आवाज़",
        "hi": MADHUR, "en": "en-IN-PrabhatNeural",
        "rate": -10, "pitch": -5, "expr": 85, "sent": 0.65, "para": 1.3,
        "fx": {"hp": 70, "echo": "0.8:0.8:70:0.15"},
    },
    "🌃 Night Voice": {
        "desc": "शांत, रात जैसी मुलायम आवाज़",
        "hi": SWARA, "en": "en-IN-NeerjaNeural",
        "rate": -8, "pitch": -3, "expr": 55, "sent": 0.50, "para": 1.0,
        "fx": {"lp": 7000},
    },
    "⚫ Dread Tone": {
        "desc": "भारी, डर पैदा करने वाली और बहुत धीमी टोन",
        "hi": MADHUR, "en": "en-US-JasonNeural",
        "rate": -20, "pitch": -14, "expr": 85, "sent": 0.80, "para": 1.6,
        "fx": {"semi": -2.5, "echo": "0.8:0.88:200:0.35"},
    },
    "🧙 Old Baba Storyteller": {
        "desc": "बुज़ुर्ग कहानीकार की भारी, धीमी आवाज़",
        "hi": MADHUR, "en": "en-GB-RyanNeural",
        "rate": -14, "pitch": -6, "expr": 70, "sent": 0.55, "para": 1.1,
        "fx": {"semi": -2, "hp": 100, "lp": 4800},
    },
    "👧 Child Voice": {
        "desc": "बच्चे जैसी ऊँची, चंचल आवाज़",
        "hi": SWARA, "en": "en-US-JennyNeural",
        "rate": 6, "pitch": 14, "expr": 80, "sent": 0.35, "para": 0.8,
        "fx": {"semi": 2.5},
    },
    "😈 Villain": {
        "desc": "खलनायक: बहुत गहरी, धीमी, खतरनाक",
        "hi": MADHUR, "en": "en-US-GuyNeural",
        "rate": -12, "pitch": -16, "expr": 90, "sent": 0.60, "para": 1.2,
        "fx": {"semi": -3.5, "echo": "0.8:0.8:30:0.3"},
    },
    "🦸 Hero Narrator": {
        "desc": "साफ़, भरोसेमंद, सामान्य कथावाचक",
        "hi": MADHUR, "en": "en-US-ChristopherNeural",
        "rate": 0, "pitch": 0, "expr": 65, "sent": 0.40, "para": 0.8,
        "fx": {},
    },
    "📻 Radio Announcer": {
        "desc": "रेडियो / फोन जैसी आवाज़",
        "hi": MADHUR, "en": "en-US-GuyNeural",
        "rate": 6, "pitch": 2, "expr": 50, "sent": 0.30, "para": 0.7,
        "fx": {"hp": 300, "lp": 3600},
    },
    "🤖 Robot Voice": {
        "desc": "मशीन जैसी धातु वाली आवाज़",
        "hi": SWARA, "en": "en-US-JennyNeural",
        "rate": 0, "pitch": -2, "expr": 10, "sent": 0.35, "para": 0.7,
        "fx": {"lp": 4000, "echo": "0.8:0.88:8:0.5"},
    },
    "🧕 Gentle Grandma": {
        "desc": "नानी / दादी जैसी नरम, धीमी आवाज़",
        "hi": SWARA, "en": "en-GB-SoniaNeural",
        "rate": -14, "pitch": -4, "expr": 60, "sent": 0.55, "para": 1.1,
        "fx": {"lp": 5500},
    },
    "💃 Bold Female Narrator": {
        "desc": "आत्मविश्वास वाली साफ़ महिला आवाज़",
        "hi": SWARA, "en": "en-US-AriaNeural",
        "rate": 2, "pitch": 0, "expr": 70, "sent": 0.40, "para": 0.8,
        "fx": {},
    },
    # एक ही आवाज़ दोनों भाषाओं में (प्रयोगात्मक; Hindi न चले तो अपने-आप Madhur / Swara लग जाती है)
    "🌐 Andrew Multilingual": {
        "desc": "एक ही आवाज़ Hindi + English दोनों में (प्रयोगात्मक)",
        "hi": "en-US-AndrewMultilingualNeural", "en": "en-US-AndrewMultilingualNeural", "hi_fb": MADHUR,
        "rate": -4, "pitch": -2, "expr": 70, "sent": 0.45, "para": 1.0, "fx": {},
    },
    "🌐 Ava Multilingual": {
        "desc": "एक ही आवाज़ Hindi + English दोनों में (प्रयोगात्मक)",
        "hi": "en-US-AvaMultilingualNeural", "en": "en-US-AvaMultilingualNeural", "hi_fb": SWARA,
        "rate": -4, "pitch": -1, "expr": 70, "sent": 0.45, "para": 1.0, "fx": {},
    },
    "🌐 Brian Multilingual": {
        "desc": "एक ही आवाज़ Hindi + English दोनों में (प्रयोगात्मक)",
        "hi": "en-US-BrianMultilingualNeural", "en": "en-US-BrianMultilingualNeural", "hi_fb": MADHUR,
        "rate": -4, "pitch": -2, "expr": 70, "sent": 0.45, "para": 1.0, "fx": {},
    },
    "🌐 Emma Multilingual": {
        "desc": "एक ही आवाज़ Hindi + English दोनों में (प्रयोगात्मक)",
        "hi": "en-US-EmmaMultilingualNeural", "en": "en-US-EmmaMultilingualNeural", "hi_fb": SWARA,
        "rate": -4, "pitch": -1, "expr": 70, "sent": 0.45, "para": 1.0, "fx": {},
    },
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

# ================= FFMPEG HELPERS =================
def apply_ffmpeg(seg: AudioSegment, filters: list) -> AudioSegment:
    """ffmpeg के audio filters लगाता है (speed, pitch, echo, EQ वगैरह)।"""
    if not filters:
        return seg
    ffmpeg = AudioSegment.converter or which("ffmpeg") or "ffmpeg"
    tin = os.path.join(OUTPUT_DIR, f"fx_{uuid.uuid4().hex}_in.wav")
    tout = os.path.join(OUTPUT_DIR, f"fx_{uuid.uuid4().hex}_out.wav")
    try:
        seg.export(tin, format="wav")
        r = subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", tin, "-af", ",".join(filters), tout],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg error: {r.stderr[-300:]}")
        return AudioSegment.from_file(tout, format="wav")
    finally:
        for p in (tin, tout):
            if os.path.exists(p):
                os.remove(p)


def fx_filters(fx: dict, sr: int) -> list:
    f = []
    semi = fx.get("semi")
    if semi:
        factor = 2 ** (semi / 12.0)
        f += [f"asetrate={int(sr * factor)}", f"aresample={sr}", f"atempo={1 / factor:.5f}"]
    if fx.get("speed") and abs(fx["speed"] - 1.0) > 0.01:
        f.append(f"atempo={fx['speed']:.3f}")
    if fx.get("hp"):
        f.append(f"highpass=f={int(fx['hp'])}")
    if fx.get("lp"):
        f.append(f"lowpass=f={int(fx['lp'])}")
    if fx.get("echo"):
        f.append(f"aecho={fx['echo']}")
    if fx.get("gain_db"):
        f.append(f"volume={fx['gain_db']}dB")
    return f


def pad_for_echo(seg: AudioSegment, fx: dict) -> AudioSegment:
    if fx.get("echo"):
        tail = AudioSegment.silent(duration=900, frame_rate=seg.frame_rate)
        tail = tail.set_channels(seg.channels).set_sample_width(seg.sample_width)
        return seg + tail
    return seg


# ================= SCRIPT PARSING =================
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
    fallbacks = {"hi": cfg["hi_fb"], "en": cfg["en_fb"]}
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
                fallbacks[tag[0]] = None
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
                    if voices["hi"] == voices["en"]:
                        runs = [("hi", sent)]  # एक ही आवाज़: वाक्य न तोड़ें
                    else:
                        runs = split_language_runs(sent, cfg["min_en"])

                    for k, (lang, txt) in enumerate(runs):
                        txt = txt.strip('"“”‘’ ')
                        if not re.search(r"\w", txt):
                            continue
                        voice, fb = voices[lang], fallbacks[lang]
                        if is_dlg and lang == "hi" and cfg["dlg_hi_voice"]:
                            voice, fb = cfg["dlg_hi_voice"], None
                        if k > 0:
                            plan.append({"kind": "pause", "ms": 40})
                        plan.append({
                            "kind": "speech", "text": txt, "voice": voice,
                            "fallback": fb, "rate": rate, "pitch": pitch,
                        })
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
            candidates = [it["voice"]]
            if it.get("fallback") and it["fallback"] != it["voice"]:
                candidates.append(it["fallback"])
            last_err = None
            ok = False
            for ci, voice in enumerate(candidates):
                for attempt in range(3 if ci == 0 else 2):
                    try:
                        comm = edge_tts.Communicate(
                            text=it["text"], voice=voice,
                            rate=f"{it['rate']:+d}%", pitch=f"{it['pitch']:+d}Hz",
                        )
                        await comm.save(it["path"])
                        if os.path.exists(it["path"]) and os.path.getsize(it["path"]) > 0:
                            ok = True
                            break
                    except Exception as e:  # noqa: BLE001
                        last_err = e
                    await asyncio.sleep(0.7 * (attempt + 1))
                if ok:
                    break
            if not ok:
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
            sample_width=2, frame_rate=TTS_RATE, channels=1,
        )

        fx = cfg["fx"] if cfg["use_fx"] else {}
        if fx:
            final = pad_for_echo(final, fx)
            final = apply_ffmpeg(final, fx_filters(fx, final.frame_rate))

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


# ================= EDITOR HELPERS =================
ECHO_PRESETS = {
    "कोई नहीं": None,
    "Room (हल्की गूँज)": "0.8:0.88:60:0.4",
    "Hall (बड़ा कमरा)": "0.8:0.9:500|1000:0.3|0.2",
    "Cave (गुफ़ा)": "0.8:0.88:6|60|200|400:0.4|0.3|0.25|0.2",
}


def load_audio_bytes(data: bytes, name: str) -> AudioSegment:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else None
    try:
        return AudioSegment.from_file(io.BytesIO(data), format=ext)
    except Exception:
        raise
