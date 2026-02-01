# TTS Model Options for Natural Indian Hindi Voice

## Option 1: mms-tts-hin (Recommended for Python 3.12)
- Model: `facebook/mms-tts-hin`
- Pros: Works with transformers, lightweight, good quality
- Cons: Slightly less natural than XTTS v2
- Installation: Already have transformers, just need to add model

## Option 2: Orpheus-tts-hi
- Model: `SachinTelecmi/Orpheus-tts-hi`
- Pros: Large 3B parameter model, very natural, supports Hindi+English
- Cons: Larger model size, slower generation
- Installation: Requires additional dependencies

## Option 3: Coqui XTTS v2 (Best quality, but requires Python 3.11)
- Model: `viraj8899/hindi-tts-finetuned` or `coqui/XTTS-v2`
- Pros: Best quality, fine-tuned on IndicTTS dataset, very natural
- Cons: Requires Python < 3.12 (would need Python 3.11 environment)
- Installation: `pip install TTS` (but won't work with Python 3.12)

## Current Setup: edge_tts
- Pros: Already working, fast, no model loading
- Cons: Less natural than transformer models trained on Indian datasets
- Current voice: `hi-IN-MadhurNeural`

