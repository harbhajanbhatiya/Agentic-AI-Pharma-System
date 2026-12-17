import logging
import os
from app.services.order_extraction_service import extract_simple_medicine_order, extract_catalogue_batch
from app.services.medicine_recognition_service import recognize_medicine
from app.services.inventory_service import catalogue_prompt_terms
from pathlib import Path
from threading import Lock, Timer
import gc
from io import BytesIO
import av
import numpy as np


from faster_whisper import WhisperModel
from time import perf_counter


BASE_DIR = Path(__file__).resolve().parents[2]

MODEL_DIR = BASE_DIR / "data" / "whisper_models"

MAX_AUDIO_SIZE = 5 * 1024 * 1024

MAX_AUDIO_DURATION = 30

SUPPORTED_LANGUAGES = {
    "en",
    "hi",
    "mr"
}

_model = None

_model_lock = Lock()

_idle_timer = None

_idle_generation = 0

MODEL_IDLE_TIMEOUT = 180
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")
BEAM = int(os.getenv("WHISPER_BEAM_SIZE", "3"))
if WHISPER_MODEL not in {"base", "small"} or not 1 <= BEAM <= 5:
    raise ValueError("Invalid Whisper model or beam size.")
logger = logging.getLogger(__name__)



def vocabulary_prompt(language):
    override = os.getenv(f"WHISPER_PROMPT_{language.upper()}")
    if override is not None:
        return override[:300] or None
    if language != "en":
        return None
    terms = ", ".join(catalogue_prompt_terms())
    return ("Pharmacy shopping. Medicine, milligrams, tablets, capsules, cart, checkout. " + terms)[:300]


def release_idle_model(generation):

    global _model
    global _idle_timer

    with _model_lock:

        if generation != _idle_generation:

            return

        if _model is not None:

            _model = None

            gc.collect()

            print(
                "[MEMORY] Idle Whisper model released."
            )

        _idle_timer = None


def schedule_model_release():

    global _idle_timer
    global _idle_generation

    _idle_generation += 1

    if _idle_timer is not None:

        _idle_timer.cancel()

    _idle_timer = Timer(
        MODEL_IDLE_TIMEOUT,
        release_idle_model,
        args=(_idle_generation,)
    )

    _idle_timer.daemon = True

    _idle_timer.start()


def get_speech_model():

    global _model

    if _model is None:

        _model = WhisperModel(
            WHISPER_MODEL,
            device="cpu",
            compute_type="int8",
            cpu_threads=2,
            num_workers=1,
            download_root=str(MODEL_DIR),
            local_files_only=True
        )

    return _model


def decode_audio_compatible(audio_bytes: bytes):

    frames = []
    total_samples = 0

    sampling_rate = 16000

    max_samples = (
        MAX_AUDIO_DURATION * sampling_rate
    )

    with av.open(
        BytesIO(audio_bytes),
        mode="r"
    ) as container:

        if not container.streams.audio:
            raise ValueError("No audio stream found.")

        resampler = av.AudioResampler(
            format="s16",
            layout="mono",
            rate=sampling_rate
        )

        def collect(frame):

            nonlocal total_samples

            samples = frame.to_ndarray().flatten()

            total_samples += samples.size

            if total_samples > max_samples:

                raise ValueError(
                    "Please keep voice commands "
                    "under 30 seconds."
                )

            frames.append(samples)

        for frame in container.decode(audio=0):

            for resampled in resampler.resample(frame):

                collect(resampled)

        for resampled in resampler.resample(None):

            collect(resampled)

    if not frames:

        raise ValueError("No valid audio was detected.")

    audio = np.concatenate(frames)

    return audio.astype(np.float32) / 32768.0

def transcribe_audio(
    audio_bytes: bytes,
    language: str = "en"
):

    if not audio_bytes:

        raise ValueError("No audio was received.")

    if len(audio_bytes) > MAX_AUDIO_SIZE:

        raise ValueError("Audio exceeds the 5 MB limit.")

    if language not in SUPPORTED_LANGUAGES:

        raise ValueError("Unsupported language.")

    requested_at = perf_counter()

    with _model_lock:

        started = perf_counter()

        queue_time = started - requested_at

        audio = decode_audio_compatible(audio_bytes)

        duration = len(audio) / 16000

        if float(np.max(np.abs(audio))) < 0.001:
            return {"text": "", "language": language, "duration": round(duration, 2),
                    "segments": [], "medicine_suggestions": []}

        model = get_speech_model()

        try:
            segments, info = model.transcribe(
                audio,
                language=language,
                task="transcribe",
                beam_size=BEAM,
                vad_filter=True,
                vad_parameters={
                    "min_silence_duration_ms": 500,
                    "speech_pad_ms": 400
                },
                condition_on_previous_text=False,
                temperature=0.0,
                initial_prompt=vocabulary_prompt(language),
            )
            details = [
                {"text": segment.text.strip(), "start": segment.start, "end": segment.end,
                 "avg_logprob": segment.avg_logprob, "no_speech_prob": segment.no_speech_prob}
                for segment in segments if segment.text.strip()
            ]
        finally:
            schedule_model_release()
        elapsed = perf_counter() - started

    text = " ".join(segment["text"] for segment in details)
    from app.services.language_service import normalize_multilingual_command
    command = normalize_multilingual_command(text)
    order = extract_catalogue_batch(command) or extract_simple_medicine_order(command)
    suggestions = [
        recognize_medicine(" ".join(filter(None, (item.medicine, item.dosage, item.unit))))
        for item in order.items[:10]
    ] if order else []
    logger.info("Whisper model=%s language=%s elapsed=%.2fs duration=%.2fs queue=%.2fs",
                WHISPER_MODEL, language, elapsed, duration, queue_time)
    return {"text": text, "language": info.language, "duration": round(duration, 2),
            "segments": details, "processing_seconds": round(elapsed, 2),
            "medicine_suggestions": suggestions}
