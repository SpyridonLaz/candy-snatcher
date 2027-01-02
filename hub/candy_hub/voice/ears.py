"""Understanding speech: takes Claude's own voice out of the microphone's sound, tells whether someone speaks, and writes down the words."""

from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np
import onnxruntime

from .signal import RATE

BLOCK = 512  # samples the speech detection looks at, 32 ms
FRAME = 160  # samples the echo removal works on
_CONTEXT = 64
# The recognizer has no sign for the final Greek s.
_FINAL_S = re.compile(r"(?<=[\u0370-\u03ff\u1f00-\u1fff])<unk>")


def session(path: Path, threads: int | None = None) -> onnxruntime.InferenceSession:
    """threads: None for half of the processor, so the window and a video stay smooth."""
    return onnxruntime.InferenceSession(str(path), options(threads), providers=["CPUExecutionProvider"])


def options(threads: int | None = None) -> onnxruntime.SessionOptions:
    made = onnxruntime.SessionOptions()
    made.intra_op_num_threads = threads or max(2, min(6, (os.cpu_count() or 4) // 2))
    made.log_severity_level = 3
    return made


class Ears:
    """The models. One set serves every conversation."""

    def __init__(self, folder: Path):
        import onnx_asr

        self._detector = session(folder / "silero" / "model.onnx", 1)
        self._writer = onnx_asr.load_model(
            "nemo-parakeet-tdt-0.6b-v3", folder / "parakeet", quantization="int8", sess_options=options(), providers=["CPUExecutionProvider"],
        )
        self.words(np.zeros(RATE, np.float32))  # the first time takes longer

    def listen(self) -> Hearing:
        return Hearing(self._detector)

    def words(self, sound: np.ndarray) -> str:
        edge = np.zeros(RATE // 5, np.float32)
        found = self._writer.recognize(np.concatenate((edge, sound, edge)), sample_rate=RATE)
        return " ".join(_FINAL_S.sub("ς", str(found)).replace("<unk>", "").split())


class Hearing:
    """One conversation's microphone. Not for more than one thread."""

    def __init__(self, detector: onnxruntime.InferenceSession):
        from pywebrtc_audio import AudioProcessor

        self._detector = detector
        self._cleaner = AudioProcessor(sample_rate=RATE, echo_cancellation=True, noise_suppression=True, high_pass_filter=True, auto_gain_control=False)
        self._near = self._far = self._clean = np.zeros(0, np.float32)
        self._state = np.zeros((2, 1, 128), np.float32)
        self._context = np.zeros((1, _CONTEXT), np.float32)

    def __call__(self, near: np.ndarray, far: np.ndarray) -> list[tuple[np.ndarray, float]]:
        """near: from the microphone; far: what went to the speakers in the same time. Gives cleaned blocks and how likely each holds speech."""
        self._near, self._far = np.concatenate((self._near, near)), np.concatenate((self._far, far))
        whole = min(len(self._near), len(self._far)) // FRAME * FRAME
        if whole:
            clean = self._cleaner.process(self._near[:whole].copy(), self._far[:whole].copy())
            self._near, self._far = self._near[whole:], self._far[whole:]
            self._clean = np.concatenate((self._clean, clean))
        found = []
        while len(self._clean) >= BLOCK:
            block, self._clean = self._clean[:BLOCK], self._clean[BLOCK:]
            found.append((block, self._chance(block)))
        return found

    def _chance(self, block: np.ndarray) -> float:
        out, self._state = self._detector.run(
            ["output", "stateN"], {"input": np.concatenate((self._context, block[None]), 1), "state": self._state, "sr": np.array(RATE)},
        )
        self._context = block[None, -_CONTEXT:]
        return float(out[0, 0])
