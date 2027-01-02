"""Plain work on sound: other rates, and what is on its way to the speakers. Sound is mono, float32, from -1 to 1."""

from __future__ import annotations

import math
import threading
from collections import deque

import numpy as np

RATE = 16_000  # what the listening parts work with
FADE = 0.03  # seconds; a hard cut clicks
BACK = 0.3  # seconds said again when Claude goes on after a pause
LOW = 0.2  # the volume while the user may be speaking


class Resampler:
    """Changes the rate piece by piece, without clicks between the pieces."""

    def __init__(self, source: int, target: int):
        shared = math.gcd(source, target)
        self._up, self._down = target // shared, source // shared
        cut = min(1.0, target / source) * 0.95
        self._half = math.ceil(16 / cut)
        x = np.arange(1 - self._half, self._half + 1)[None] - np.arange(self._up)[:, None] / self._up
        table = np.sinc(cut * x) * np.cos(np.clip(x / self._half, -1, 1) * np.pi / 2) ** 2
        self._table = (table / table.sum(1, keepdims=True)).astype(np.float32)
        self._kept = np.zeros(self._half - 1, np.float32)
        self._at = 0  # the next sample to make, in 1/up of a source sample from the start of _kept

    def __call__(self, piece: np.ndarray) -> np.ndarray:
        if self._up == self._down:
            return piece
        data = np.concatenate((self._kept, piece))
        count = max(0, ((len(data) - 2 * self._half + 1) * self._up - 1 - self._at) // self._down + 1)
        places, phases = np.divmod(self._at + np.arange(count) * self._down, self._up)
        made = (data[places[:, None] + np.arange(2 * self._half)] * self._table[phases]).sum(1) if count else np.zeros(0, np.float32)
        used, self._at = divmod(self._at + count * self._down, self._up)
        self._kept = data[used:]
        return made


def resample(sound: np.ndarray, source: int, target: int) -> np.ndarray:
    """A whole clip, in pieces of a second so it takes little memory."""
    if source == target:
        return sound
    change = Resampler(source, target)
    sound = np.concatenate((sound, np.zeros(source // 100, np.float32)))
    return np.concatenate([change(sound[at:at + source]) for at in range(0, len(sound), source)])


class Speaker:
    """What Claude says. One thread adds sentences, the sound device's thread takes the sound out."""

    def __init__(self, rate: int):
        self.rate = rate
        self._lock = threading.Lock()
        self._clips: deque[tuple[str, np.ndarray]] = deque()
        self._at = 0  # in the first clip
        self._begun = False  # it, and not only again after a pause
        self._gain = self._wanted = 1.0
        self._tail = np.zeros(0, np.float32)  # the end of something that was cut off
        self._told: list[str] = []  # sentences begun since the last clear
        self._recent: deque[str] = deque(maxlen=3)
        self.played = 0.0  # seconds of speech in all; the echo removal needs some to learn the room

    @property
    def busy(self) -> bool:
        return bool(self._clips)

    @property
    def recent(self) -> str:
        """The last sentences that were played, to know Claude's own voice by its words."""
        with self._lock:
            return " ".join(self._recent)

    def add(self, text: str, sound: np.ndarray) -> None:
        with self._lock:
            self._clips.append((text, sound))

    def pause(self) -> None:
        with self._lock:
            self._wanted = 0.0

    def lower(self, wanted: bool) -> None:
        with self._lock:
            if self._wanted:  # not while it pauses
                self._wanted = LOW if wanted else 1.0

    def resume(self) -> None:
        with self._lock:
            if not self._wanted:
                self._at = max(0, self._at - int(BACK * self.rate))
            self._wanted = 1.0

    def heard(self) -> str:
        """The words that have come out since the last clear, the last one about right."""
        with self._lock:
            if not self._clips or not self._begun:
                return " ".join(self._told)
            text, sound = self._clips[0]
            words = text.split()
            return " ".join([*self._told[:-1], *words[: round(len(words) * self._at / len(sound))]])

    def clear(self) -> None:
        """Says nothing more of what it had."""
        with self._lock:
            if self._clips and self._gain:
                left = self._clips[0][1][self._at:self._at + int(FADE * self.rate)]
                self._tail = left * np.linspace(self._gain, 0, len(left), dtype=np.float32)
            self._clips.clear()
            self._told.clear()
            self._at, self._begun, self._gain, self._wanted = 0, False, 1.0, 1.0

    def read(self, count: int) -> np.ndarray:
        """The next samples; silence when there is nothing to say."""
        out = np.zeros(count, np.float32)
        with self._lock:
            filled = min(count, len(self._tail))
            out[:filled], self._tail = self._tail[:filled], self._tail[filled:]
            if not self._gain and not self._wanted:
                return out
            start = filled
            while filled < count and self._clips:
                text, sound = self._clips[0]
                if not self._begun:
                    self._begun = True
                    self._told.append(text)
                    self._recent.append(text)
                part = sound[self._at:self._at + count - filled]
                out[filled:filled + len(part)] = part
                filled += len(part)
                self._at += len(part)
                self.played += len(part) / self.rate
                if self._at >= len(sound):
                    self._clips.popleft()
                    self._at, self._begun = 0, False
            if self._gain != self._wanted:
                way = 1 if self._wanted > self._gain else -1
                gains = self._gain + way * np.arange(1, count - start + 1, dtype=np.float32) / (FADE * self.rate)
                gains = np.minimum(gains, self._wanted) if way > 0 else np.maximum(gains, self._wanted)
                out[start:] *= gains
                self._gain = float(gains[-1]) if len(gains) else self._gain
            elif self._gain != 1:
                out[start:] *= self._gain
        return out
