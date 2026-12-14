# SPDX-License-Identifier: Apache-2.0
"""synthetic speech for tests and benches, made with the voices that ship with windows (sapi).

this is test tooling: it gives us repeatable wav files with known words in them without
recording a person. everything produced here is labelled synthetic in the evidence, and it
says nothing about how well a real voice in a real room gets recognised.

optional spoken feedback (off by default) uses the same engine, see `say`.
"""
from __future__ import annotations

from pathlib import Path

_SAFT_16K_16BIT_MONO = 18
_SSFM_CREATE_FOR_WRITE = 3


def voices() -> list[str]:
    import comtypes.client
    v = comtypes.client.CreateObject("SAPI.SpVoice")
    toks = v.GetVoices()
    return [toks.Item(i).GetDescription() for i in range(toks.Count)]


def synth_wav(text: str, path: Path, voice_index: int = 0, rate: int = 0) -> str:
    """write `text` as 16 kHz mono pcm. returns the voice name used."""
    import comtypes.client
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    v = comtypes.client.CreateObject("SAPI.SpVoice")
    toks = v.GetVoices()
    tok = toks.Item(voice_index % toks.Count)
    v.Voice = tok
    v.Rate = rate
    fs = comtypes.client.CreateObject("SAPI.SpFileStream")
    fs.Format.Type = _SAFT_16K_16BIT_MONO
    fs.Open(str(path), _SSFM_CREATE_FOR_WRITE, False)
    try:
        v.AudioOutputStream = fs
        v.Speak(text, 0)
    finally:
        fs.Close()
    return tok.GetDescription()


def say(text: str) -> None:
    """spoken feedback through the default output. only called when voice.tts is on."""
    import comtypes.client
    v = comtypes.client.CreateObject("SAPI.SpVoice")
    v.Speak(text[:200], 1)   # 1 = async, don't hold up the caller
