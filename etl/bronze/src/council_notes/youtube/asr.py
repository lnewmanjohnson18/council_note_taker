"""Approach 2: download the video's audio and regenerate a transcript with ASR.

This is the fallback for videos with captions disabled (or non-YouTube
sources later). Two steps:

1. yt-dlp downloads the best audio-only stream (m4a â€” no ffmpeg
   post-processing needed).
2. faster-whisper transcribes it. faster-whisper decodes audio through
   PyAV, so no system ffmpeg install is required either.

faster-whisper is an optional dependency (``pip install council-notes[asr]``)
because the model download is ~150MB+ and most council channels do have
auto-captions.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .captions import extract_video_id
from ..models import CaptionSegment, Transcript

logger = logging.getLogger(__name__)


def download_audio(url_or_id: str, out_dir: Path) -> tuple[Path, dict]:
    """Download the audio-only stream; returns (audio_path, video_info)."""
    import yt_dlp

    video_id = extract_video_id(url_or_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}")
        path = Path(ydl.prepare_filename(info))
    return path, info


def transcribe(
    url_or_id: str,
    work_dir: Path,
    model_size: str = "base.en",
    keep_audio: bool = False,
) -> Transcript:
    """Download audio and run Whisper over it."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "ASR fallback requires faster-whisper: pip install council-notes[asr]"
        ) from exc

    video_id = extract_video_id(url_or_id)
    audio_path, info = download_audio(video_id, work_dir)
    logger.info("Transcribing %s with Whisper %s (this can take a while)",
                audio_path.name, model_size)

    try:
        try:
            segments, asr_info = _run_whisper(audio_path, model_size, "auto")
        except RuntimeError as exc:
            # "auto" picks CUDA when a GPU is present even if the CUDA
            # runtime DLLs aren't installed; fall back to CPU
            logger.warning("GPU transcription failed (%s); retrying on CPU", exc)
            segments, asr_info = _run_whisper(audio_path, model_size, "cpu")
    finally:
        if not keep_audio:
            audio_path.unlink(missing_ok=True)

    return Transcript(
        video_id=video_id,
        segments=segments,
        source="asr",
        title=info.get("title"),
        channel=info.get("channel") or info.get("uploader"),
        language=asr_info.language,
        metadata={"backend": "faster-whisper", "model": model_size},
    )


def _run_whisper(audio_path: Path, model_size: str, device: str):
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device=device, compute_type="auto")
    raw_segments, asr_info = model.transcribe(str(audio_path), vad_filter=True)
    # materialize inside this call so device errors surface here (the
    # transcribe() result is a lazy generator)
    segments = [
        CaptionSegment(text=s.text.strip(), start=s.start, duration=s.end - s.start)
        for s in raw_segments
        if s.text.strip()
    ]
    return segments, asr_info
