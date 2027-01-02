"""Speaking with Supertonic. The way from text to sound follows Supertone's own example (MIT, Supertone Inc.)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unicodedata import normalize

import numpy as np

from .ears import session

STEPS = 5  # more sound a little better and take longer
SPEED = 1.05
LONGEST = 300  # characters at once

_GREEK = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")
_LATIN = re.compile(r"[A-Za-z]")
_LINK = re.compile(r"(?:https?://|www\.)\S*[^\s.,;:!?)\]]")
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2190-\u21ff\ufe0f\u200d♡♥©®™\\\\]+")
_SIGNS = str.maketrans({"–": "-", "‑": "-", "—": "-", "_": " ", "“": '"', "”": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "´": "'", "`": "'",
                        "[": " ", "]": " ", "|": " ", "/": " ", "#": " ", "*": " ", "<": " ", ">": " "})


def language(text: str) -> str:
    return "el" if len(_GREEK.findall(text)) > len(_LATIN.findall(text)) else "en"


def spoken(text: str) -> str:
    """As it is said aloud; "" when there is nothing to say."""
    greek = language(_LINK.sub("", text)) == "el"
    link = " ένας σύνδεσμος " if greek else " a link "
    text = _EMOJI.sub(" ", _LINK.sub(link, text)).translate(_SIGNS).replace("@", " at ").replace("&", " και " if greek else " and ")
    text = re.sub(r"\s+([,.!?;:])", r"\1", " ".join(text.split()))
    if not re.search(r"\w", text):
        return ""
    return text if re.search(r"[.!?;:,'\")}…]$", text) else f"{text}."


class Mouth:
    def __init__(self, folder: Path):
        folder = folder / "supertonic"
        self._folder = folder
        self._length, self._reader, self._painter, self._maker = (
            session(folder / f"{name}.onnx") for name in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")
        )
        settings = json.loads((folder / "tts.json").read_text("utf-8"))
        self._signs: list[int] = json.loads((folder / "unicode_indexer.json").read_text("utf-8"))
        self.rate: int = settings["ae"]["sample_rate"]
        self._step: int = settings["ae"]["base_chunk_size"] * settings["ttl"]["chunk_compress_factor"]
        self._depth: int = settings["ttl"]["latent_dim"] * settings["ttl"]["chunk_compress_factor"]
        self._styles: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self._chance = np.random.default_rng()

    def _style(self, voice: str) -> tuple[np.ndarray, np.ndarray]:
        if voice not in self._styles:
            data = json.loads((self._folder / f"{voice}.json").read_text("utf-8"))
            self._styles[voice] = tuple(np.array(data[part]["data"], np.float32).reshape(1, *data[part]["dims"][1:]) for part in ("style_ttl", "style_dp"))
        return self._styles[voice]

    def say(self, text: str, voice: str) -> np.ndarray:
        """The sound of one sentence, at `rate`. Empty when there is nothing to say."""
        text = spoken(text[:LONGEST])
        if not text:
            return np.zeros(0, np.float32)
        tongue = language(text)
        codes = [ord(sign) for sign in f"<{tongue}>{normalize('NFKD', text)}</{tongue}>"]
        ids = np.array([[self._signs[code] if code < len(self._signs) else -1 for code in codes]], np.int64)
        ids = ids[:, ids[0] >= 0]  # signs it does not know
        mask = np.ones((1, 1, ids.shape[1]), np.float32)
        look, pace = self._style(voice)
        seconds = float(self._length.run(None, {"text_ids": ids, "style_dp": pace, "text_mask": mask})[0].reshape(-1)[0]) / SPEED
        meaning = self._reader.run(None, {"text_ids": ids, "style_ttl": look, "text_mask": mask})[0]
        samples = int(seconds * self.rate)
        steps = -(-samples // self._step)
        sound = self._chance.standard_normal((1, self._depth, steps), np.float32)
        whole = np.ones((1, 1, steps), np.float32)
        for step in range(STEPS):
            sound = self._painter.run(None, {
                "noisy_latent": sound, "text_emb": meaning, "style_ttl": look, "text_mask": mask, "latent_mask": whole,
                "current_step": np.array([step], np.float32), "total_step": np.array([STEPS], np.float32),
            })[0]
        return self._maker.run(None, {"latent": sound})[0].reshape(-1)[:samples].astype(np.float32)
