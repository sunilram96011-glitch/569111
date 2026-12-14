"""
Script-to-Audio Studio Pro v2
- Ek hi character Hindi (Devanagari) + English dono bolta hai (auto language switch)
- Segment editor (text / voice / speed / pitch / pause edit, reorder, delete, regenerate)
- SRT subtitles, pronunciation dictionary, background music + auto-ducking
- Normalize, speed fine-tune, [slow]/[fast] tags, quick preview, word/duration counter
- Batch mode, persistent history, ZIP download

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
import json
import math
import os
import re
import time
import uuid
import zipfile

import edge_tts
import streamlit as st
from pydub import AudioSegment
from pydub.effects import normalize as pd_normalize

st.set_page_config(page_title="Script-to-Audio Studio Pro", page_icon="🎙️", layout="wide")

# ----------------------------------------------------------------------------
# Paths / constants
# ----------------------------------------------------------------------------
OUTPUT_DIR = "generated_audio"
SEG_DIR = os.path.join(OUTPUT_DIR, "segments")
TMP_DIR = os.path.join(OUTPUT_DIR, "tmp")
HISTORY_FILE = os.path.join(OUTPUT_DIR, "history.json")
for _d in (OUTPUT_DIR, SEG_DIR, TMP_DIR):
    os.makedirs(_d, exist_ok=True)

TTS_FRAME_RATE = 24000  # edge-tts output: 24 kHz mono

# Har "character" ek hi insaan hai jiske paas Hindi aur English dono voices hain
CHARACTERS = {
    "male": {
        "label": "👨 Male — Hindi: Madhur + English: Prabhat (Indian)",
        "short": "Male (IN)",
        "hi": "hi-IN-MadhurNeural",
        "en": "en-IN-PrabhatNeural",
    },
    "male_us": {
        "label": "👨 Male — Hindi: Madhur + English: Christopher (US)",
        "short": "Male (US)",
        "hi": "hi-IN-MadhurNeural",
        "en": "en-US-ChristopherNeural",
    },
    "female": {
        "label": "👩 Female — Hindi: Swara + English: Neerja (Indian)",
        "short": "Female (IN)",
        "hi": "hi-IN-SwaraNeural",
        "en": "en-IN-NeerjaNeural",
    },
    "female_us": {
        "label": "👩 Female — Hindi: Swara + English: Aria (US)",
        "short": "Female (US)",
        "hi": "hi-IN-SwaraNeural",
        "en": "en-US-AriaNeural",
    },
}

# [voice:xxx] tags ke naam
ALIASES = {
    "male": "male", "madhur": "male", "prabhat": "male",
    "male_us": "male_us", "christopher": "male_us",
    "female": "female", "swara": "female", "neerja": "female",
    "female_us": "female_us", "aria": "female_us",
}

LANG_MODES = {
    "auto": "🔀 Auto (Hindi ↔ English apne aap)",
    "hi": "🇮🇳 Sab kuch Hindi voice se",
    "en": "🇬🇧 Sab kuch English voice se",
}

PRESETS = {
    "Custom (मैनुअल सेटिंग)": {"rate": 0, "pitch": 0},
    "Storytelling (कहानी / धीमी और गहरी आवाज़)": {"rate": -10, "pitch": -4},
    "News / Explainer (तेज़ और स्पष्ट)": {"rate": 10, "pitch": 2},
    "Energetic / Promo (जोशीली आवाज़)": {"rate": 15, "pitch": 6},
    "Calm / Meditation (शांत आवाज़)": {"rate": -20, "pitch": -6},
}

TAG_RE = re.compile(
    r"(\[pause\s*[\d.]+\s*s\]|\[voice:[A-Za-z0-9_]+\]|\[/?(?:slow|fast)\])",
    flags=re.IGNORECASE,
)
SENT_SPLIT_RE = re.compile(r"(?<=[।.!?])\s+")

TAG_OPTIONS = [
    "[voice:male]", "[voice:male_us]", "[voice:female]", "[voice:female_us]",
    "[pause 1s]", "[pause 2s]", "[slow]", "[/slow]", "[fast]", "[/fast]",
]


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def has_speech(text: str) -> bool:
    return any(ch.isalnum() for ch in text)


def char_lang(ch: str):
    if "\u0900" <= ch <= "\u097F":
        return "hi"
    if ch.isascii() and ch.isalpha():
        return "en"
    return None  # digits / punctuation / space: pichhli language ke saath chipak jaate hain


def split_runs(text: str):
    """Text ko (lang, text) tukdon me todta hai: Devanagari -> hi, Latin -> en."""
    runs, buf, cur = [], [], None
    for ch in text:
        lang = char_lang(ch)
        if lang is None or cur is None or lang == cur:
            if lang is not None and cur is None:
                cur = lang
            buf.append(ch)
        else:
            runs.append((cur, "".join(buf)))
            buf, cur = [ch], lang
    if buf:
        runs.append((cur or "hi", "".join(buf)))
    return runs


def parse_pron(raw: str):
    pairs = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s*(?:=>|=)\s*", line, maxsplit=1)
        if len(parts) == 2 and parts[0]:
            pairs.append((parts[0], parts[1]))
    pairs.sort(key=lambda p: -len(p[0]))
    return pairs


def apply_pron(text: str, pairs) -> str:
    for src, dst in pairs:
        text = re.sub(re.escape(src), lambda _m, d=dst: d, text, flags=re.IGNORECASE)
    return text


def estimate_duration(script: str, rate: int, sent_pause: float, para_pause: float, auto_pause: bool):
    clean = TAG_RE.sub(" ", script)
    words = len(clean.split())
    wpm = 140 * (100 + rate) / 100
    secs = words / max(wpm, 40) * 60
    if auto_pause:
        secs += len(re.findall(r"[।.!?]+(?:\s|$)", clean)) * sent_pause
        secs += len(re.findall(r"\n\s*\n", clean)) * para_pause
    for m in re.findall(r"\[pause\s*([\d.]+)\s*s\]", script, flags=re.IGNORECASE):
        try:
            secs += float(m)
        except ValueError:
            pass
    return words, secs


def fmt_time(secs: float) -> str:
    secs = int(round(secs))
    return f"{secs // 60}:{secs % 60:02d}"


def srt_time(ms: int) -> str:
    ms = max(0, int(ms))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def build_srt(subs) -> str:
    lines = []
    for i, (start, end, text) in enumerate(subs, 1):
        lines += [str(i), f"{srt_time(start)} --> {srt_time(end)}", text.strip(), ""]
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Script parsing -> segments
# ----------------------------------------------------------------------------
def new_segment(text, char, rate, pitch, pause):
    return {
        "id": uuid.uuid4().hex[:8],
        "text": text,
        "char": char,
        "rate": int(clamp(rate, -50, 50)),
        "pitch": int(clamp(pitch, -30, 30)),
        "pause": round(float(pause), 2),
        "path": None,
        "dur": 0,
        "sig": None,
    }


def parse_script(script, char, rate, pitch, sent_pause, para_pause, auto_pause):
    script = script.replace("\r\n", "\n").replace("\r", "\n")
    segs = []
    cur_char, offset = char, 0

    for tok in TAG_RE.split(script):
        if not tok:
            continue
        low = tok.strip().lower()

        if low.startswith("[pause"):
            m = re.search(r"([\d.]+)", low)
            try:
                secs = float(m.group(1))
            except (ValueError, AttributeError):
                continue
            if segs:
                segs[-1]["pause"] = round(segs[-1]["pause"] + secs, 2)
            else:
                segs.append(new_segment("", cur_char, rate, pitch, secs))
            continue
        if low.startswith("[voice:"):
            key = low[len("[voice:"):-1]
            cur_char = ALIASES.get(key, cur_char)
            continue
        if low in ("[slow]", "[fast]"):
            offset = -25 if low == "[slow]" else 25
            continue
        if low in ("[/slow]", "[/fast]"):
            offset = 0
            continue

        paras = re.split(r"\n\s*\n", tok)
        for pi, para in enumerate(paras):
            para = para.strip()
            if not para:
                continue
            is_break = pi < len(paras) - 1
            sentences = [s.strip() for s in SENT_SPLIT_RE.split(para.replace("\n", " ")) if s.strip()]
            for si, sent in enumerate(sentences):
                last = si == len(sentences) - 1
                if auto_pause:
                    pause = para_pause if (last and is_break) else sent_pause
                else:
                    pause = 0.0
                segs.append(new_segment(sent, cur_char, rate + offset, pitch, pause))
    return segs


# ----------------------------------------------------------------------------
# TTS
# ----------------------------------------------------------------------------
async def _run_jobs(jobs):
    sem = asyncio.Semaphore(5)

    async def one(text, voice, rate, pitch, path):
        async with sem:
            last = None
            for _ in range(3):
                try:
                    comm = edge_tts.Communicate(
                        text=text, voice=voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz"
                    )
                    await comm.save(path)
                    if os.path.exists(path) and os.path.getsize(path) > 0:
                        return
                except Exception as e:  # noqa: BLE001
                    last = e
                await asyncio.sleep(0.8)
            raise RuntimeError(f"Edge TTS fail hua: {last}")

    await asyncio.gather(*(one(*j) for j in jobs))


def seg_sig(seg, S):
    return (seg["text"], seg["char"], seg["rate"], seg["pitch"], S["mode"], S["en_off"], S["pron_raw"])


def plan_runs(text, S):
    text = apply_pron(text, S["pron"])
    if S["mode"] == "auto":
        runs = split_runs(text)
    else:
        runs = [(S["mode"], text)]
    return [(lang, t.strip()) for lang, t in runs if has_speech(t)]


def synthesize_segments(segs, S):
    """Sab segments ki audio ek saath (parallel) banata hai."""
    plan, jobs, tmp_files = [], [], []
    try:
        for seg in segs:
            paths = []
            if seg["text"].strip():
                char = CHARACTERS[seg["char"]]
                for lang, t in plan_runs(seg["text"], S):
                    p = os.path.join(TMP_DIR, f"{uuid.uuid4().hex}.mp3")
                    tmp_files.append(p)
                    rate = int(clamp(seg["rate"] + (S["en_off"] if lang == "en" else 0), -90, 100))
                    pitch = int(clamp(seg["pitch"], -100, 100))
                    jobs.append((t, char[lang], rate, pitch, p))
                    paths.append(p)
            plan.append(paths)

        if jobs:
            asyncio.run(_run_jobs(jobs))

        for seg, paths in zip(segs, plan):
            if seg.get("path") and os.path.exists(seg["path"]):
                os.remove(seg["path"])
            if not paths:
                seg["path"], seg["dur"], seg["sig"] = None, 0, seg_sig(seg, S)
                continue
            audio = None
            for p in paths:
                a = AudioSegment.from_file(p, format="mp3")
                audio = a if audio is None else audio + a
            out = os.path.join(SEG_DIR, f"seg_{uuid.uuid4().hex[:10]}.mp3")
            audio.export(out, format="mp3")
            seg["path"], seg["dur"], seg["sig"] = out, len(audio), seg_sig(seg, S)
    finally:
        for p in tmp_files:
            if os.path.exists(p):
                os.remove(p)


# ----------------------------------------------------------------------------
# Mixing
# ----------------------------------------------------------------------------
def change_speed(audio, speed: float):
    tmp = os.path.join(TMP_DIR, f"speed_{uuid.uuid4().hex}.wav")
    try:
        audio.export(tmp, format="wav", parameters=["-filter:a", f"atempo={speed}"])
        return AudioSegment.from_file(tmp, format="wav")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def apply_ducking(music, intervals, duck_db, ramp=250, merge_gap=900, step=10):
    """Jab voice bole to music dheemi (smooth ramp ke saath), pause me wapas tez."""
    if not intervals:
        return music
    merged = []
    for s, e in sorted(intervals):
        if merged and s - merged[-1][1] <= merge_gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    total = len(music)

    def ramp_pieces(a, b, from_db, to_db):
        out = []
        n = max(1, (b - a) // step)
        for i in range(n):
            x = a + i * step
            y = b if i == n - 1 else x + step
            if y <= x:
                continue
            g = from_db + (to_db - from_db) * ((i + 1) / n)
            out.append((music[x:y] + g)._data)
        return out

    chunks, pos = [], 0
    for s, e in merged:
        s, e = min(s, total), min(e, total)
        d0 = max(pos, s - ramp)
        if d0 > pos:
            chunks.append(music[pos:d0]._data)
        if s > d0:
            chunks += ramp_pieces(d0, s, 0, duck_db)
        if e > s:
            chunks.append((music[s:e] + duck_db)._data)
        u1 = min(total, e + ramp)
        if u1 > e:
            chunks += ramp_pieces(e, u1, duck_db, 0)
        pos = max(pos, u1)
    if pos < total:
        chunks.append(music[pos:total]._data)
    return music._spawn(b"".join(chunks))


def render_final(segs, opts, music_bytes, S):
    """Segments -> final AudioSegment + subtitles [(start_ms, end_ms, text)]."""
    stale = [s for s in segs if s["text"].strip() and (not s["path"] or s["sig"] != seg_sig(s, S))]
    if stale:
        synthesize_segments(stale, S)

    voice = AudioSegment.silent(duration=0, frame_rate=TTS_FRAME_RATE)
    intervals, subs, t = [], [], 0
    for seg in segs:
        start = t
        if seg["path"] and os.path.exists(seg["path"]):
            a = AudioSegment.from_file(seg["path"], format="mp3")
            voice += a
            t += len(a)
            intervals.append((start, t))
            subs.append((start, t, seg["text"]))
        pause_ms = int(seg["pause"] * 1000)
        if pause_ms > 0:
            voice += AudioSegment.silent(duration=pause_ms, frame_rate=TTS_FRAME_RATE)
            t += pause_ms

    if len(voice) == 0:
        raise ValueError("स्क्रिप्ट में बोलने लायक कोई टेक्स्ट नहीं मिला।")

    speed = opts["speed"]
    if abs(speed - 1.0) > 0.01:
        voice = change_speed(voice, speed)
        intervals = [(int(s / speed), int(e / speed)) for s, e in intervals]
        subs = [(int(s / speed), int(e / speed), txt) for s, e, txt in subs]

    if opts["normalize"]:
        voice = pd_normalize(voice, headroom=1.0)

    final = voice
    if music_bytes:
        voice44 = voice.set_frame_rate(44100).set_channels(2)
        music = AudioSegment.from_file(io.BytesIO(music_bytes)).set_frame_rate(44100).set_channels(2)
        total = len(voice44) + 1500
        if len(music) < 1:
            raise ValueError("Music file khaali hai।")
        music = (music * (total // len(music) + 1))[:total]
        music = music + opts["music_db"]
        if opts["duck"]:
            music = apply_ducking(music, intervals, -abs(opts["duck_db"]))
        music = music.fade_in(800).fade_out(1500)
        final = music.overlay(voice44)
        if opts["normalize"]:
            final = pd_normalize(final, headroom=1.0)
    return final, subs


def export_final(audio, subs, fmt, stem=None):
    stem = stem or f"output_{uuid.uuid4().hex[:10]}"
    path = os.path.join(OUTPUT_DIR, f"{stem}.{fmt}")
    audio.export(path, format=fmt)
    srt_path = os.path.join(OUTPUT_DIR, f"{stem}.srt")
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(build_srt(subs))
    return path, srt_path


# ----------------------------------------------------------------------------
# History (disk par save)
# ----------------------------------------------------------------------------
def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [h for h in data if os.path.exists(h.get("path", ""))]
    except Exception:  # noqa: BLE001
        return []


def save_history(history):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def add_history(path, srt_path, label, preview):
    st.session_state.history.insert(
        0,
        {
            "path": path,
            "srt": srt_path,
            "label": label,
            "preview": preview[:80].replace("\n", " "),
            "created": time.strftime("%Y-%m-%d %H:%M"),
        },
    )
    save_history(st.session_state.history)


# ----------------------------------------------------------------------------
# Session state
# ----------------------------------------------------------------------------
st.session_state.setdefault("history", load_history())
st.session_state.setdefault("segments", [])
st.session_state.setdefault("script_text", "")
st.session_state.setdefault("last_export", None)
st.session_state.setdefault("batch_zip", None)
st.session_state.setdefault("hist_zip", None)


# ----------------------------------------------------------------------------
# Sidebar (sab settings)
# ----------------------------------------------------------------------------
with st.sidebar:
    st.title("🎙️ Audio Studio Pro")

    st.subheader("🎭 Character")
    char_key = st.selectbox("Main character", list(CHARACTERS), format_func=lambda k: CHARACTERS[k]["label"])
    mode = st.selectbox("Language mode", list(LANG_MODES), format_func=lambda k: LANG_MODES[k])
    st.caption("Auto mode me Devanagari हिंदी voice से और English (Latin) शब्द English voice से बोले जाते हैं।")

    preset_choice = st.selectbox("Quick Voice Preset", list(PRESETS))
    rate_val = st.slider("Speech Rate (%)", -50, 50, PRESETS[preset_choice]["rate"], 1, key=f"rate_{preset_choice}")
    pitch_val = st.slider("Pitch (Hz)", -30, 30, PRESETS[preset_choice]["pitch"], 1, key=f"pitch_{preset_choice}")
    en_off = st.slider("English शब्दों की extra speed (%)", -30, 30, 0, 1)

    with st.expander("🔤 Pronunciation Dictionary"):
        st.caption("हर लाइन में: `गलत शब्द = सही उच्चारण`  (# से शुरू लाइन ignore)")
        pron_raw = st.text_area(
            "Dictionary",
            value="YouTube = यूट्यूब\nAI = ए आई",
            height=120,
            label_visibility="collapsed",
        )

    st.divider()
    st.subheader("⏸️ Auto-Pause")
    auto_pause = st.toggle("वाक्यों और पैराग्राफ पर pause", value=True)
    sent_pause = st.slider("Sentence Pause (sec)", 0.0, 2.0, 0.4, 0.1) if auto_pause else 0.4
    para_pause = st.slider("Paragraph Pause (sec)", 0.2, 3.0, 0.8, 0.1) if auto_pause else 0.8

    st.divider()
    with st.expander("🎚️ Mix & Export", expanded=False):
        music_file = st.file_uploader("Background music (mp3/wav)", type=["mp3", "wav", "m4a", "ogg"])
        music_db = st.slider("Music volume (dB)", -40, 0, -20, 1)
        duck = st.toggle("Auto-ducking (voice पर music धीमा)", value=True)
        duck_db = st.slider("Ducking amount (dB)", 3, 30, 12, 1)
        normalize_on = st.toggle("Normalize volume", value=True)
        speed = st.slider("Final speed", 0.7, 1.5, 1.0, 0.05)
        export_fmt = st.selectbox("Export Format", ["mp3", "wav"])

S = {
    "mode": mode,
    "en_off": en_off,
    "pron": parse_pron(pron_raw),
    "pron_raw": pron_raw,
}
OPTS = {
    "music_db": music_db,
    "duck": duck,
    "duck_db": duck_db,
    "normalize": normalize_on,
    "speed": speed,
    "fmt": export_fmt,
}
PREVIEW_OPTS = {**OPTS, "speed": 1.0}
MUSIC_BYTES = music_file.getvalue() if music_file else None


def parse_current(script):
    return parse_script(script, char_key, rate_val, pitch_val, sent_pause, para_pause, auto_pause)


# ----------------------------------------------------------------------------
# Segment-editor callbacks
# ----------------------------------------------------------------------------
def _find(sid):
    for i, s in enumerate(st.session_state.segments):
        if s["id"] == sid:
            return i
    return -1


def cb_delete(sid):
    i = _find(sid)
    if i >= 0:
        seg = st.session_state.segments.pop(i)
        if seg.get("path") and os.path.exists(seg["path"]):
            os.remove(seg["path"])


def cb_move(sid, direction):
    i = _find(sid)
    j = i + direction
    segs = st.session_state.segments
    if i >= 0 and 0 <= j < len(segs):
        segs[i], segs[j] = segs[j], segs[i]


def cb_add(sid):
    i = _find(sid)
    base = st.session_state.segments[i]
    seg = new_segment("", base["char"], base["rate"], base["pitch"], sent_pause)
    st.session_state.segments.insert(i + 1, seg)


def cb_insert_tag():
    tag = st.session_state.get("tag_choice", "")
    st.session_state.script_text = (st.session_state.get("script_text", "").rstrip() + "\n" + tag + " ").lstrip("\n")


# ----------------------------------------------------------------------------
# Tabs
# ----------------------------------------------------------------------------
tab_script, tab_edit, tab_export, tab_batch, tab_hist = st.tabs(
    ["✍️ Script", "✂️ Edit Segments", "🎬 Export", "📦 Batch", "🕒 History"]
)

# ===== TAB 1: SCRIPT =====
with tab_script:
    st.header("🎙️ Script → Audio")
    col_main, col_tools = st.columns([2.2, 1])

    with col_main:
        up = st.file_uploader("स्क्रिप्ट फ़ाइल अपलोड करें (.txt)", type=["txt"], key="script_upload")
        if up is not None:
            sig = (up.name, up.size)
            if st.session_state.get("loaded_file") != sig:
                st.session_state.script_text = up.getvalue().decode("utf-8", errors="ignore")
                st.session_state.loaded_file = sig

        st.text_area(
            "यहाँ अपनी स्क्रिप्ट लिखें या पेस्ट करें (Hindi + English दोनों चलेंगे)",
            key="script_text",
            height=280,
            placeholder="नमस्ते दोस्तों! Welcome to my channel. आज हम बात करेंगे Artificial Intelligence के बारे में।",
        )
        script_text = st.session_state.script_text

        words, secs = estimate_duration(script_text, rate_val, sent_pause, para_pause, auto_pause)
        secs = secs / speed
        m1, m2, m3 = st.columns(3)
        m1.metric("Words", words)
        m2.metric("अनुमानित अवधि", fmt_time(secs))
        m3.metric("Segments (अनुमान)", len(parse_current(script_text)) if script_text.strip() else 0)

        b1, b2 = st.columns(2)
        if b1.button("🎧 Quick Preview (पहली 2 लाइन)", use_container_width=True):
            prev = [s for s in parse_current(script_text) if s["text"].strip()][:2]
            if not prev:
                st.warning("कृपया पहले कोई स्क्रिप्ट लिखें।")
            else:
                try:
                    with st.spinner("Preview बन रहा है..."):
                        synthesize_segments(prev, S)
                        audio, _ = render_final(prev, PREVIEW_OPTS, None, S)
                        buf = io.BytesIO()
                        audio.export(buf, format="mp3")
                    st.audio(buf.getvalue(), format="audio/mp3")
                except Exception as e:  # noqa: BLE001
                    st.error(f"Error: {e}")
                finally:
                    for s in prev:
                        if s.get("path") and os.path.exists(s["path"]):
                            os.remove(s["path"])

        if b2.button("⚙️ Generate Segments", type="primary", use_container_width=True):
            if not script_text.strip():
                st.warning("कृपया पहले कोई स्क्रिप्ट लिखें या फ़ाइल अपलोड करें।")
            else:
                try:
                    for old in st.session_state.segments:
                        if old.get("path") and os.path.exists(old["path"]):
                            os.remove(old["path"])
                    segs = parse_current(script_text)
                    with st.spinner(f"{len(segs)} segments की आवाज़ बन रही है..."):
                        synthesize_segments(segs, S)
                    st.session_state.segments = segs
                    st.session_state.last_export = None
                    st.success(f"{len(segs)} segments तैयार! ✂️ Edit Segments में बदलाव करें, या 🎬 Export में सीधे final audio बनाएँ।")
                except Exception as e:  # noqa: BLE001
                    st.error(f"Error: {e}")

    with col_tools:
        st.subheader("⚡ Quick Script Helpers")
        st.selectbox("Tag चुनें", TAG_OPTIONS, key="tag_choice")
        st.button("➕ Script में जोड़ें", on_click=cb_insert_tag, use_container_width=True)

        with st.expander("🎭 Voice टैग"):
            st.markdown(
                """
                - `[voice:male]` — Madhur + Prabhat (IN)
                - `[voice:male_us]` — Madhur + Christopher (US)
                - `[voice:female]` — Swara + Neerja (IN)
                - `[voice:female_us]` — Swara + Aria (US)
                """
            )
        with st.expander("⏱️ Pause / Speed टैग"):
            st.markdown(
                """
                - `[pause 1.5s]` — extra pause
                - `[slow] ... [/slow]` — धीमा बोलेगा
                - `[fast] ... [/fast]` — तेज़ बोलेगा
                """
            )
        st.info(
            "Tip: Hindi शब्द देवनागरी में लिखें (नमस्ते) और English शब्द English में (Welcome)। "
            "Roman Hindi (namaste) को English voice पढ़ेगी।"
        )

# ===== TAB 2: EDIT SEGMENTS =====
with tab_edit:
    st.header("✂️ Segment Editor")
    segs = st.session_state.segments
    if not segs:
        st.info("पहले ✍️ Script टैब में 'Generate Segments' दबाएँ।")
    else:
        st.caption(
            "हर वाक्य अलग segment है। Text, voice, speed, pitch या pause बदलें — "
            "बदले हुए segments Export के समय अपने आप दोबारा बनेंगे, या 🔄 से अभी सुनें।"
        )
        per_page = 8
        pages = max(1, math.ceil(len(segs) / per_page))
        page = st.number_input("Page", 1, pages, 1) if pages > 1 else 1
        view = segs[(page - 1) * per_page: page * per_page]

        for seg in view:
            sid = seg["id"]
            idx = _find(sid) + 1
            with st.container(border=True):
                st.markdown(f"**#{idx}**")
                seg["text"] = st.text_area(
                    "Text", value=seg["text"], key=f"t_{sid}", height=80, label_visibility="collapsed"
                )
                c1, c2, c3, c4 = st.columns(4)
                keys = list(CHARACTERS)
                seg["char"] = c1.selectbox(
                    "Voice", keys, index=keys.index(seg["char"]),
                    format_func=lambda k: CHARACTERS[k]["short"], key=f"c_{sid}",
                )
                seg["rate"] = c2.slider("Rate %", -50, 50, int(seg["rate"]), key=f"r_{sid}")
                seg["pitch"] = c3.slider("Pitch Hz", -30, 30, int(seg["pitch"]), key=f"p_{sid}")
                seg["pause"] = round(
                    c4.number_input("Pause after (s)", 0.0, 10.0, float(seg["pause"]), 0.1, key=f"pa_{sid}"), 2
                )

                a1, a2, a3, a4, a5 = st.columns(5)
                if a1.button("🔄 Regenerate", key=f"rg_{sid}", use_container_width=True):
                    try:
                        with st.spinner("बन रहा है..."):
                            synthesize_segments([seg], S)
                    except Exception as e:  # noqa: BLE001
                        st.error(f"Error: {e}")
                a2.button("⬆️", key=f"up_{sid}", on_click=cb_move, args=(sid, -1), use_container_width=True)
                a3.button("⬇️", key=f"dn_{sid}", on_click=cb_move, args=(sid, 1), use_container_width=True)
                a4.button("➕ Below", key=f"ad_{sid}", on_click=cb_add, args=(sid,), use_container_width=True)
                a5.button("🗑️", key=f"dl_{sid}", on_click=cb_delete, args=(sid,), use_container_width=True)

                if seg.get("path") and os.path.exists(seg["path"]):
                    st.audio(seg["path"])
                elif seg["text"].strip():
                    st.caption("⚠️ अभी audio नहीं बनी — 🔄 Regenerate दबाएँ (Export पर अपने आप बन जाएगी)।")

# ===== TAB 3: EXPORT =====
with tab_export:
    st.header("🎬 Final Audio + Subtitles")
    segs = st.session_state.segments
    if not segs:
        st.info("पहले ✍️ Script टैब में 'Generate Segments' दबाएँ।")
    else:
        st.write(
            f"**{len(segs)} segments** | Music: {'✅ ' + music_file.name if music_file else '❌ नहीं'} | "
            f"Normalize: {'✅' if normalize_on else '❌'} | Speed: {speed}x | Format: {export_fmt}"
        )
        if st.button("🎬 Build Final Audio", type="primary", use_container_width=True):
            try:
                with st.spinner("Final audio बन रही है..."):
                    audio, subs = render_final(segs, OPTS, MUSIC_BYTES, S)
                    path, srt_path = export_final(audio, subs, export_fmt)
                preview = " ".join(s["text"] for s in segs if s["text"])
                add_history(path, srt_path, CHARACTERS[char_key]["short"], preview)
                st.session_state.last_export = {"path": path, "srt": srt_path, "fmt": export_fmt}
            except Exception as e:  # noqa: BLE001
                st.session_state.last_export = None
                st.error(f"Error: {e}")

        le = st.session_state.last_export
        if le and os.path.exists(le["path"]):
            st.success("ऑडियो सफलतापूर्वक तैयार हो गया है!")
            st.audio(le["path"], format=f"audio/{le['fmt']}")
            with open(le["path"], "rb") as f:
                audio_bytes = f.read()
            with open(le["srt"], "r", encoding="utf-8") as f:
                srt_text = f.read()
            d1, d2 = st.columns(2)
            d1.download_button(
                "⬇️ Download Audio", audio_bytes, file_name=os.path.basename(le["path"]),
                mime=f"audio/{le['fmt']}", use_container_width=True,
            )
            d2.download_button(
                "⬇️ Download Subtitles (.srt)", srt_text, file_name=os.path.basename(le["srt"]),
                mime="text/plain", use_container_width=True,
            )
            with st.expander("📄 Subtitles देखें"):
                st.code(srt_text, language="text")

# ===== TAB 4: BATCH =====
with tab_batch:
    st.header("📦 Batch Mode")
    st.caption("कई .txt फ़ाइलें एक साथ — हर फ़ाइल की अलग audio + SRT (sidebar की सेटिंग्स के साथ)।")
    files = st.file_uploader("Script files", type=["txt"], accept_multiple_files=True, key="batch_files")
    if st.button("🚀 Generate All", disabled=not files, use_container_width=True):
        zbuf = io.BytesIO()
        ok = 0
        try:
            with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
                prog = st.progress(0.0)
                for n, fobj in enumerate(files, 1):
                    stem = os.path.splitext(fobj.name)[0]
                    text = fobj.getvalue().decode("utf-8", errors="ignore")
                    try:
                        segs_b = parse_current(text)
                        if not any(s["text"].strip() for s in segs_b):
                            st.warning(f"{fobj.name}: खाली स्क्रिप्ट, skip।")
                            continue
                        synthesize_segments(segs_b, S)
                        audio, subs = render_final(segs_b, OPTS, MUSIC_BYTES, S)
                        path, srt_path = export_final(audio, subs, export_fmt)
                        add_history(path, srt_path, CHARACTERS[char_key]["short"], text)
                        zf.write(path, f"{stem}.{export_fmt}")
                        zf.write(srt_path, f"{stem}.srt")
                        for s in segs_b:
                            if s.get("path") and os.path.exists(s["path"]):
                                os.remove(s["path"])
                        ok += 1
                    except Exception as e:  # noqa: BLE001
                        st.error(f"{fobj.name}: {e}")
                    prog.progress(n / len(files))
            st.session_state.batch_zip = zbuf.getvalue() if ok else None
            if ok:
                st.success(f"{ok} फ़ाइलें तैयार!")
        except Exception as e:  # noqa: BLE001
            st.error(f"Error: {e}")
    if st.session_state.batch_zip:
        st.download_button(
            "⬇️ Download All (ZIP)", st.session_state.batch_zip,
            file_name="batch_audio.zip", mime="application/zip", use_container_width=True,
        )

# ===== TAB 5: HISTORY =====
with tab_hist:
    st.header("🕒 Generated Audio History")
    hist = st.session_state.history
    if not hist:
        st.info("अभी तक कोई ऑडियो जनरेट नहीं किया गया है।")
    else:
        h1, h2 = st.columns(2)
        if h1.button("📦 सब का ZIP बनाएँ", use_container_width=True):
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
                for item in hist:
                    for key in ("path", "srt"):
                        p = item.get(key)
                        if p and os.path.exists(p):
                            zf.write(p, os.path.basename(p))
            st.session_state.hist_zip = zbuf.getvalue()
        if h2.button("🗑️ Clear All History", use_container_width=True):
            for item in hist:
                for key in ("path", "srt"):
                    p = item.get(key)
                    if p and os.path.exists(p):
                        os.remove(p)
            st.session_state.history = []
            st.session_state.hist_zip = None
            st.session_state.last_export = None
            save_history([])
            st.rerun()
        if st.session_state.hist_zip:
            st.download_button(
                "⬇️ Download ZIP", st.session_state.hist_zip,
                file_name="all_audio.zip", mime="application/zip", use_container_width=True,
            )

        for idx, item in enumerate(hist):
            with st.container(border=True):
                st.write(f"**#{idx + 1} | {item.get('label', '')} | {item.get('created', '')}**")
                st.caption(f"Preview: {item.get('preview', '')}")
                if os.path.exists(item["path"]):
                    st.audio(item["path"])
