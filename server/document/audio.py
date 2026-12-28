"""Opens recordings, and hands out their sound in pieces that fit in memory."""
from collections.abc import Iterator
from pathlib import Path

AUDIO_TYPES = (".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac", ".aac")
MAX_HOURS = 4
RATE = 16_000  # samples a second, which the speech model expects
PIECE = 300 * RATE  # 5 minutes
SEARCH = 30 * RATE  # a piece ends at the quietest moment of its last 30 seconds
QUIET = RATE // 4
SETUP = "Audio search is not set up. Run `python -m search.speech` in server/."


class SpeechUnavailable(ValueError):
    """The message is safe to show to whoever is uploading."""


def is_audio(path: str) -> bool:
    return Path(path).suffix.lower() in AUDIO_TYPES


def clock(seconds: float) -> str:
    """Such as 7:05 or 1:07:05."""
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"


def _open(path: str):
    try:
        import av
    except ImportError as error:
        raise SpeechUnavailable(SETUP) from error
    try:
        recording = av.open(path)
    except (av.FFmpegError, OSError) as error:
        raise ValueError("This file is not a readable recording.") from error
    if not recording.streams.audio:
        recording.close()
        raise ValueError("This file has no sound in it.")
    return recording


def _samples(recording) -> Iterator:
    """The sound as one channel of numbers, a little at a time."""
    import av

    resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
    for packet in recording.demux(recording.streams.audio[0]):
        try:
            frames = packet.decode()
        except av.InvalidDataError:
            continue  # a damaged moment; the rest can still be heard
        for frame in frames:
            frame.pts = None
            for part in resampler.resample(frame):
                yield part.to_ndarray().reshape(-1)
    for part in resampler.resample(None):
        yield part.to_ndarray().reshape(-1)


def check_recording(path: str) -> None:
    """Raises ValueError when it cannot be used. Reads only the start."""
    recording = _open(path)
    with recording:
        if (recording.duration or 0) > MAX_HOURS * 3600 * 1_000_000:  # in microseconds
            raise ValueError(f"This recording is longer than {MAX_HOURS} hours.")
        if next(_samples(recording), None) is None:
            raise ValueError("This file is not a readable recording.")


def _quietest(sound) -> int:
    """Where to cut, so that no word is cut in two."""
    import numpy

    start = len(sound) - SEARCH
    loud = numpy.abs(sound[start:start + SEARCH // QUIET * QUIET]).reshape(-1, QUIET).mean(axis=1)
    return start + int(loud.argmin()) * QUIET + QUIET // 2


def pieces(path: str) -> Iterator[tuple[float, object]]:
    """The recording in parts of about 5 minutes, as (its start in seconds, sound)."""
    import numpy

    waiting, length = [], 0
    with _open(path) as recording:
        # in a video the sound may begin a little later than the picture
        sound = recording.streams.audio[0]
        late = float((sound.start_time or 0) * sound.time_base) - (recording.start_time or 0) / 1_000_000
        start = round(max(0.0, late) * RATE)
        for part in _samples(recording):
            waiting.append(part)
            length += len(part)
            if length < PIECE:
                continue
            sound = numpy.concatenate(waiting)
            cut = _quietest(sound)
            yield start / RATE, sound[:cut]
            start += cut
            waiting, length = [sound[cut:]], length - cut
    if length:
        yield start / RATE, numpy.concatenate(waiting)
