"""Opens videos, and takes a picture from them every few seconds."""
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from document.audio import MAX_HOURS, SETUP, SpeechUnavailable, is_audio

VIDEO_TYPES = (".mp4", ".m4v", ".mov", ".webm", ".mkv")
EVERY = 5  # seconds between pictures, or more in a long video
MAX_FRAMES = 600
LONGEST_SIDE = 1920  # pixels, enough to read text on a screen
GRID = (64, 36)  # a frame is compared with the one before as this many squares
CHANGED = 12  # of 255 shades; less is noise
FEWEST = 4  # changed squares; fewer is a blinking cursor or a clock


@dataclass
class Frame:
    number: int
    seconds: float
    picture: object


def is_video(path: str) -> bool:
    return Path(path).suffix.lower() in VIDEO_TYPES


def is_recording(path: str) -> bool:
    return is_audio(path) or is_video(path)


def _open(path: str):
    try:
        import av
    except ImportError as error:
        raise SpeechUnavailable(SETUP) from error
    try:
        video = av.open(path)
    except (av.FFmpegError, OSError) as error:
        raise ValueError("This file is not a readable video.") from error
    if not video.streams.video:
        video.close()
        raise ValueError("There is no moving picture in this file.")
    return video


def _decoded(video) -> Iterator[tuple[float, object]]:
    """The frames with their time in seconds."""
    import av

    stream = video.streams.video[0]
    stream.codec_context.thread_type = "AUTO"
    stream.codec_context.skip_frame = "NONREF"  # faster, and enough for one every few seconds
    begin = (video.start_time or 0) / 1_000_000
    for packet in video.demux(stream):
        try:
            frames = packet.decode()
        except av.InvalidDataError:
            continue  # a damaged moment; the rest can still be seen
        for frame in frames:
            if frame.time is not None:
                yield max(0.0, frame.time - begin), frame


def _picture(frame):
    """The frame as it is shown: not too large, and upright, as phones only note the turn."""
    scale = min(1, LONGEST_SIDE / max(frame.width, frame.height))
    picture = frame.to_image(width=round(frame.width * scale), height=round(frame.height * scale))
    return picture.rotate(frame.rotation, expand=True) if frame.rotation else picture


def check_video(path: str) -> None:
    """Raises ValueError when it cannot be used. Reads only the start."""
    with _open(path) as video:
        if (video.duration or 0) > MAX_HOURS * 3600 * 1_000_000:  # in microseconds
            raise ValueError(f"This video is longer than {MAX_HOURS} hours.")
        if next(_decoded(video), None) is None:
            raise ValueError("This file is not a readable video.")


def has_sound(path: str) -> bool:
    with _open(path) as video:
        return bool(video.streams.audio)


def frames(path: str) -> Iterator[Frame]:
    """A picture every few seconds, when it differs from the one before."""
    import numpy

    before, due, number = None, 0.0, 0
    with _open(path) as video:
        every = max(EVERY, (video.duration or 0) / 1_000_000 / MAX_FRAMES)
        for seconds, frame in _decoded(video):
            if seconds < due:
                continue
            due = seconds + every
            picture = _picture(frame)
            squares = numpy.asarray(picture.convert("L").resize(GRID, 4), numpy.int16)  # 4: averages
            if squares.max() - squares.min() < 8:
                continue  # one colour, such as the black at the start
            if before is not None and before.shape == squares.shape and (
                    numpy.abs(squares - before) > CHANGED).sum() < FEWEST:
                continue
            before = squares
            number += 1
            yield Frame(number, seconds, picture)
            if number == MAX_FRAMES:
                return
