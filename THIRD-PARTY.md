# Third-party software in Candy Snatcher

| Part | Licence | Source |
|---|---|---|
| FFmpeg (`ffmpeg.exe`, a separate program; build without GPL parts) | LGPL 3 | https://ffmpeg.org, build: https://github.com/BtbN/FFmpeg-Builds |
| FFmpeg libraries that come with Qt (`av*.dll`, `sw*.dll` in `_internal\PySide6`) | LGPL 2.1 or later | https://ffmpeg.org, https://code.qt.io |
| Qt 6, PySide6 (separate, replaceable libraries in `_internal\PySide6`) | LGPL 3 | https://code.qt.io, https://www.qt.io |
| yt-dlp | Unlicense | https://github.com/yt-dlp/yt-dlp |
| Deno (not included; downloaded when you install it under Settings) | MIT | https://github.com/denoland/deno |
| Python | PSF | https://www.python.org |
| yt-dlp-ejs | Unlicense, MIT and ISC | https://github.com/yt-dlp/ejs |
| Starlette, Uvicorn, websockets | BSD 3-Clause | https://github.com/encode, https://github.com/python-websockets/websockets |
| Click, idna | BSD 3-Clause | https://github.com/pallets/click, https://github.com/kjd/idna |
| AnyIO, h11, urllib3, charset-normalizer, Brotli, setuptools | MIT | https://github.com/agronholm/anyio, https://github.com/python-hyper/h11, https://github.com/urllib3/urllib3, https://github.com/jawah/charset_normalizer, https://github.com/google/brotli, https://github.com/pypa/setuptools |
| MCP Python SDK (mcp, mcp-types) | MIT | https://github.com/modelcontextprotocol/python-sdk |
| Pydantic (with pydantic-core), annotated-types, typing-inspection | MIT | https://github.com/pydantic, https://github.com/annotated-types/annotated-types |
| attrs, jsonschema (with its specifications), referencing, rpds-py | MIT | https://github.com/python-attrs/attrs, https://github.com/python-jsonschema, https://github.com/crate-py/rpds |
| PyJWT, truststore | MIT | https://github.com/jpadilla/pyjwt, https://github.com/sethmlarson/truststore |
| cryptography | Apache 2.0 or BSD 3-Clause | https://github.com/pyca/cryptography |
| cffi | MIT-0 | https://github.com/python-cffi/cffi |
| pycparser, sse-starlette | BSD 3-Clause | https://github.com/eliben/pycparser, https://github.com/sysid/sse-starlette |
| httpx2, httpcore2 | BSD 3-Clause (httpx2 also MIT) | https://github.com/pydantic/httpx2 |
| OpenTelemetry API (only its interface; nothing is sent), python-multipart | Apache 2.0 | https://github.com/open-telemetry/opentelemetry-python, https://github.com/Kludex/python-multipart |
| NumPy | BSD 3-Clause (parts 0BSD, MIT, Zlib, CC0) | https://github.com/numpy/numpy |
| ONNX Runtime | MIT | https://github.com/microsoft/onnxruntime |
| onnx-asr | MIT | https://github.com/istupakov/onnx-asr |
| pywebrtc-audio, with WebRTC's audio processing | Apache 2.0, WebRTC BSD 3-Clause | https://github.com/strands-labs/pywebrtc-audio, https://webrtc.org |
| FlatBuffers | Apache 2.0 | https://github.com/google/flatbuffers |
| Protocol Buffers | BSD 3-Clause | https://github.com/protocolbuffers/protobuf |
| packaging | Apache 2.0 or BSD 2-Clause | https://github.com/pypa/packaging |
| Parakeet TDT 0.6b v3 by NVIDIA, as ONNX by istupakov (not included; downloaded with the voice conversation; changed only in format) | CC BY 4.0 | https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3, https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx |
| Supertonic 3 by Supertone (not included; downloaded with the voice conversation) | Voices: OpenRAIL-M, with rules for their use. Example code our speaking part follows: MIT | https://huggingface.co/Supertone/supertonic-3 |
| Silero VAD (not included; downloaded with the voice conversation) | MIT | https://github.com/snakers4/silero-vad |
| pywin32 | PSF | https://github.com/mhammond/pywin32 |
| Requests | Apache 2.0 | https://github.com/psf/requests |
| certifi | MPL 2.0 | https://github.com/certifi/python-certifi |
| PyCryptodomex | BSD 2-Clause and public domain | https://github.com/Legrandin/pycryptodome |
| typing_extensions | PSF | https://github.com/python/typing_extensions |
| OpenSSL | Apache 2.0 | https://www.openssl.org |
| SQLite | public domain | https://www.sqlite.org |
| PyInstaller bootloader | GPL 2 with exception for packaged apps | https://pyinstaller.org |

Licence texts: https://www.gnu.org/licenses/lgpl-3.0.html, https://www.gnu.org/licenses/gpl-3.0.html, and in each project's repository.
