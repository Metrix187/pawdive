# Third-party notices

PawDive's own code is Apache-2.0 (see `LICENSE`). It depends on the following third-party
software and model files. **None of them are redistributed in this repository or in the source
archive.** `scripts/setup.ps1` downloads each from its publisher at a pinned version, and the
license that applies is the one shipped with that download. Exact versions and hashes are in
`requirements.lock` and `config/artifacts.lock.json`.

License identifiers below are taken from each package's own metadata or model card at the pinned
revision. If you redistribute a bundle that includes any of these, their terms apply to you.

## Runtime

| component | version | license | source |
|---|---|---|---|
| llama.cpp (`llama-server`, `llama-quantize`, ggml) | release `b13269`, Windows CUDA 12.4 build | MIT | https://github.com/ggml-org/llama.cpp |
| NVIDIA CUDA runtime libraries (`cudart64_12.dll`, `cublas64_12.dll`, `cublasLt64_12.dll`) | as shipped in llama.cpp's `cudart-llama-bin-win-cuda-12.4-x64.zip` | NVIDIA CUDA Toolkit EULA (redistributable components) | same release page |
| LLVM OpenMP runtime (`libomp.dll`) | bundled with the llama.cpp release | Apache-2.0 WITH LLVM-exception | bundled, see `LICENSE-LLVM-OpenMP` in the release |

llama.cpp bundles further MIT/Apache/BSD-licensed code (nlohmann/json, cpp-httplib, stb, miniaudio
and others); their notices ship inside the llama.cpp release and source tree.

## Model weights

Only the selected model is downloaded by default. The others are bake-off candidates, fetched on
request (`scripts/download-models.ps1 -All`).

| model | files used | license | source and pinned revision |
|---|---|---|---|
| Qwen3-VL-2B-Instruct (GGUF, Q4_K_M and Q8_0, F16 vision projector) | official GGUF files | Apache-2.0 | https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF @ `52d6c8ffea26cc873ac5ad116f8631268d7eb503` |
| GUI-Owl-1.5-2B-Instruct | upstream safetensors, converted locally to GGUF with llama.cpp's converter and quantized | MIT | https://huggingface.co/mPLUG/GUI-Owl-1.5-2B-Instruct @ `528ceaec795bbfbe6103bd79e03db849feadfb24` |
| MAI-UI-2B | upstream safetensors, converted locally to GGUF and quantized | Apache-2.0 | https://huggingface.co/Tongyi-MAI/MAI-UI-2B @ `503050934809558c8dfd2ddedaf9621fa74ac2de` |
| Streaming Zipformer transducer, English (2023-06-26), int8 encoder | ONNX files + tokens | Apache-2.0 | https://huggingface.co/csukuangfj/sherpa-onnx-streaming-zipformer-en-2023-06-26 @ `672fbf1b30579d6585301139bb363f42a0ad4a24` |
| Parakeet TDT 0.6B v2 by NVIDIA, int8 ONNX conversion by the sherpa-onnx project | ONNX files + tokens | CC-BY-4.0 | https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 @ `84b478d541cdbf0c296a7ab5f1e20a6f8f998114`, converted from https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2 |

Locally converted GGUF files are derivative files of the upstream checkpoints and stay under the
upstream license. The conversion commands and input/output hashes are recorded in
`artifacts/conversion.json`. Which model the release selects, and why, is in
`artifacts/bakeoff/summary.md`.

## Python packages (application)

| package | version | license |
|---|---|---|
| PySide6-Essentials, shiboken6 (Qt for Python; includes Qt libraries) | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| sherpa-onnx, sherpa-onnx-core (bundles ONNX Runtime, MIT) | 2.0.4 | Apache-2.0 |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| pillow | 13.0.0 | MIT-CMU |
| pydantic, pydantic-core | 2.14.4, 2.50.5 | MIT |
| annotated-types, typing-inspection | 0.8.0, 0.4.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| psutil | 7.2.2 | BSD-3-Clause |
| mss | 10.2.0 | MIT |
| comtypes | 1.5.0 | MIT |
| sounddevice (bundles PortAudio, MIT) | 0.5.6 | MIT |
| cffi | 2.1.1 | MIT-0 |
| pycparser | 3.12 | BSD-3-Clause |
| nvidia-ml-py | 13.620.70 | BSD-3-Clause |
| winrt-runtime, winrt-Windows.Foundation, .Foundation.Collections, .Globalization, .Graphics.Imaging, .Media.Ocr, .Storage.Streams (PyWinRT) | 4.2.1, 4!10.0.28000.3231 | MIT |

PySide6 and Qt are used as unmodified dynamically loaded libraries installed from PyPI, under the
LGPL-3.0 option. You can replace them with your own build by installing a different PySide6 into
the virtual environment.

## Python packages (tests and development only)

| package | version | license |
|---|---|---|
| pytest | 9.2.0 | MIT |
| pluggy | 1.7.0 | MIT |
| iniconfig | 2.3.1 | MIT |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pygments | 2.21.0 | BSD-2-Clause |
| colorama | 0.4.6 | BSD-3-Clause |

## Converter environment (optional, `.venv-tools`)

Only created if you rebuild the locally converted candidates. Not used by the application.

| package | version | license |
|---|---|---|
| torch (CPU build) | 2.15.0 | BSD-3-Clause |
| transformers, tokenizers, huggingface-hub, safetensors | 4.57.6, 0.22.2, 0.36.2, 0.8.0 | Apache-2.0 |
| sentencepiece | 0.2.3 | Apache-2.0 |
| protobuf | 4.25.9 | BSD-3-Clause |
| pyyaml, tqdm | 6.0.4, 4.70.1 | MIT; MIT AND MPL-2.0 |
| gguf (from the llama.cpp source tree) | b13269 | MIT |

## Operating system components

The speech tests synthesize audio with the Windows Speech API voices installed on the test
machine ("Microsoft David Desktop", "Microsoft Zira Desktop"). Those voices are part of Windows
and are not distributed with PawDive. Generated test audio is not committed.

Reading labels off the screen uses `Windows.Media.Ocr`, the text recogniser that ships with
Windows, through the PyWinRT bindings listed above. Nothing is downloaded for it and nothing
leaves the machine.

## Benchmarked against, not shipped

Dexter-1 0.8B by Steelman Labs (weights `SteelmanLabs/Dexter-1-0.8B`, code `Steelman-Labs/dexter`,
both Apache-2.0) was run on the test machine for comparison. Its weights and code are fetched into
git-ignored folders by whoever wants to repeat that; none of it is in this repository or in the
release archive. `rivals/dexter/` holds PawDive's own glue for driving it on Windows. PawDive is
not affiliated with Steelman Labs.

ScreenSpot-v2 (`OS-Copilot/ScreenSpot-v2` on Hugging Face, Apache-2.0) was used as a public pointing
test. Its screenshots are not in this repository. `artifacts/screenspot/*.jsonl` repeats its
instruction text and target boxes next to each system's answer, so the scores can be checked.

## Not used

No code, assets, prompts or branding from any proprietary assistant product were used. The
model-family prompt formats follow the public model cards of the models listed above.
