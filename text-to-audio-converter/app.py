import gradio as gr
import edge_tts
import asyncio
import uuid
import os
import time

from transformers import pipeline
from docx import Document
from pydub import AudioSegment
import imageio_ffmpeg
from pydub.exceptions import CouldntDecodeError

# ------------------ SETUP ------------------ #

os.makedirs("output", exist_ok=True)

RAS_MAP = {
    "anger": "Raudra",
    "sadness": "Karun",
    "fear": "Bhayanak",
    "joy": "Veer",
    "neutral": "Shant",
    "surprise": "Veer"
}

VOICE_STYLE = {
    "Veer": "excited",
    "Karun": "sad",
    "Raudra": "angry",
    "Shant": "calm",
    "Bhayanak": "whispering"
}

VOICE_BY_LANG = {
    "Hindi": "hi-IN-MadhurNeural",
    "English": "en-IN-PrabhatNeural"
}

# ------------------ LOAD EMOTION MODEL ------------------ #

emotion_pipe = pipeline(
    "text-classification",
    model="j-hartmann/emotion-english-distilroberta-base",
    return_all_scores=True
)

ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()

AudioSegment.converter = ffmpeg_path
AudioSegment.ffprobe = ffmpeg_path

# Optional: debug log (remove later)
print("Using ffmpeg binary at:", ffmpeg_path)

# ------------------ HELPERS ------------------ #

def extract_text(docx_file):
    doc = Document(docx_file)
    return " ".join(p.text for p in doc.paragraphs if p.text.strip())

def add_natural_pauses(text):
    text = text.replace('।', '। ').replace('.', '. ')
    text = text.replace('?', '? ').replace('!', '! ')
    text = text.replace(',', ', ')
    return " ".join(text.split())

def detect_ras(text, comment):
    combined = f"{comment}\n{text}" if comment else text
    scores = emotion_pipe(combined[:512])[0]
    top = max(scores, key=lambda x: x["score"])
    return RAS_MAP.get(top["label"], "Shant")

async def narrate_async(text, ras, voice, out_file):
    text = add_natural_pauses(text)

    style = VOICE_STYLE.get(ras, "calm")
    rate = "-5%"
    volume = "+0%"
    pitch = "+0Hz"

    if style == "sad":
        rate = "-10%"
        pitch = "-2Hz"
    elif style == "angry":
        rate = "+3%"
    elif style == "whispering":
        rate = "-5%"
        volume = "-15%"

    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate,
        volume=volume,
        pitch=pitch
    )
    await communicate.save(out_file)

def narrate(text, ras, voice, out_file):
    asyncio.run(narrate_async(text, ras, voice, out_file))
    time.sleep(0.2)  # allow file system to settle

def add_background(voice_file, text):
    try:
        voice = AudioSegment.from_mp3(voice_file)
    except (FileNotFoundError, CouldntDecodeError) as e:
        print("⚠️ Audio decode failed, returning raw voice:", e)
        return AudioSegment.from_mp3(voice_file) if os.path.exists(voice_file) else AudioSegment.silent(500)


    t = text.lower()
    bg = None
    if "paasa" in t or "dice" in t:
        bg = "sounds/dummy.wav"
    elif "krishna" in t:
        bg = "sounds/dummy.wav"
    elif "vanvaas" in t or "forest" in t:
        bg = "sounds/dummy.wav"
    elif "yuddh" in t or "war" in t:
        bg = "sounds/dummy.wav"

    if bg and os.path.exists(bg):
        try:
            bg_audio = AudioSegment.from_wav(bg) - 18  # lower background volume
            return bg_audio.overlay(voice)
        except Exception as e:
            print("⚠️ Background overlay failed:", e)
            return voice

    return voice

# ------------------ MAIN PIPELINE ------------------ #

def generate_audio(docx_files, comment, language):
    final_audio = AudioSegment.silent(duration=800)
    detected_ras = "Shant"

    voice = VOICE_BY_LANG[language]

    for file in docx_files:
        text = extract_text(file)
        if not text.strip():
            continue

        ras = detect_ras(text, comment)
        detected_ras = ras

        voice_file = f"output/{uuid.uuid4()}.mp3"
        narrate(text, ras, voice, voice_file)

        # mixed = add_background(voice_file, text)
        mixed = AudioSegment.from_mp3(voice_file)
        final_audio += mixed + AudioSegment.silent(duration=600)

    out_file = f"output/final_{uuid.uuid4()}.mp3"
    final_audio.export(out_file, format="mp3")

    return out_file, f"Detected Ras: {detected_ras}"

# ------------------ GRADIO UI ------------------ #

with gr.Blocks(title="Indian Cinematic Narrator") as demo:
    gr.Markdown("## 🎙️ Indian Cinematic Document Narrator")

    docx_input = gr.File(
        file_types=[".docx"],
        file_count="multiple",
        label="Upload Word Files"
    )

    language = gr.Radio(
        ["Hindi", "English"],
        value="Hindi",
        label="Narration Language"
    )

    comment = gr.Textbox(
        label="Additional Context",
        placeholder="e.g. Mythological, serious tone, reflective narration..."
    )

    generate_btn = gr.Button("🎧 Generate Narration")

    audio_out = gr.Audio(type="filepath", label="Generated Audio")
    ras_out = gr.Textbox(label="Detected Emotion (Ras)")

    generate_btn.click(
        generate_audio,
        inputs=[docx_input, comment, language],
        outputs=[audio_out, ras_out]
    )

demo.launch()
