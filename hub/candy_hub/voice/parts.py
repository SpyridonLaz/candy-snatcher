"""The files that understand and speak: fixed versions with known checksums, as in ../tools.py. Licences: THIRD-PARTY.md."""

from .. import config
from ..tools import Pack, Part

_HUB = "https://huggingface.co"
_PARAKEET = f"{_HUB}/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/14bad591109f9512ad41f964d38c55b3c5d4a67e/"
_SUPERTONIC = f"{_HUB}/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/"
_SILERO = f"{_HUB}/onnx-community/silero-vad/resolve/e71cae966052b992a7eca6b17738916ce0eca4ec/onnx/"
TERMS = f"{_HUB}/Supertone/supertonic-3/blob/3cadd1ee6394adea1bd021217a0e650ede09a323/LICENSE"
VOICES = ("F1", "F3", "M1", "M3")


def _part(base: str, folder: str, name: str, size: int, sha256: str) -> Part:
    return Part("Voice conversation", f"{folder}/{name}", base + name, size, sha256)


VOICE = Pack("voice", "Voice conversation", "Understands what you say and reads the answers aloud.", config.voice_dir, (
    _part(_PARAKEET, "parakeet", "config.json", 221, "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c"),
    _part(_PARAKEET, "parakeet", "vocab.txt", 93_939, "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d"),
    _part(_PARAKEET, "parakeet", "nemo128.onnx", 138_778, "52a876971ab68a567d3654ae5790234601146ca2808381204e00fdc5b99a3c07"),
    _part(_PARAKEET, "parakeet", "decoder_joint-model.int8.onnx", 23_543_873, "4a4a463225c6fb65618ce2d26b4a38e825a372a170b7dcbc1cd23a3e6d6dc5b0"),
    _part(_PARAKEET, "parakeet", "encoder-model.int8.onnx", 636_386_400, "9aae7296cc0207f48dab8f983a8a359ec21cf7bdc224d0e70af1a817681cc441"),
    _part(_SUPERTONIC + "onnx/", "supertonic", "duration_predictor.onnx", 3_700_147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    _part(_SUPERTONIC + "onnx/", "supertonic", "text_encoder.onnx", 36_416_150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    _part(_SUPERTONIC + "onnx/", "supertonic", "vector_estimator.onnx", 256_534_781, "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    _part(_SUPERTONIC + "onnx/", "supertonic", "vocoder.onnx", 101_424_195, "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    _part(_SUPERTONIC + "onnx/", "supertonic", "tts.json", 8_253, "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
    _part(_SUPERTONIC + "onnx/", "supertonic", "unicode_indexer.json", 277_676, "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
    _part(_SUPERTONIC + "voice_styles/", "supertonic", "F1.json", 292_046, "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
    _part(_SUPERTONIC + "voice_styles/", "supertonic", "F3.json", 290_794, "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
    _part(_SUPERTONIC + "voice_styles/", "supertonic", "M1.json", 291_748, "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
    _part(_SUPERTONIC + "voice_styles/", "supertonic", "M3.json", 290_198, "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b"),
    _part(_SILERO, "silero", "model.onnx", 2_243_022, "a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808"),
))
