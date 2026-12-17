# SPDX-License-Identifier: Apache-2.0
"""speech path, offline: a wav goes through the same queue the microphone feeds, the streaming
recogniser produces a transcript, and the final transcript (only the final) becomes an action.
the audio is synthetic (Windows SAPI). that's said out loud here because it isn't a human voice."""
import time

import numpy as np
import pytest

from fixtures.client import state_delta
from pawdive.core.state import S
from pawdive.voice import synth
from pawdive.voice.asr import SAMPLE_RATE, StreamingAsr
from pawdive.voice.audio import AudioError, WavSource, read_wav
from pawdive.voice.pipeline import VoicePipeline


@pytest.fixture(scope="module")
def asr(cfg):
    return StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s)


@pytest.fixture(scope="module")
def wavs(tmp_path_factory):
    d = tmp_path_factory.mktemp("wav")
    out = {}
    for key, text in (("apply", "click apply"), ("menu", "open the view menu and choose compact mode"),
                      ("long", "click apply then click cancel then press add one then select high")):
        out[key] = d / f"{key}.wav"
        synth.synth_wav(text, out[key])
    return out


def speak(rig, asr, wav, wait_s=12.0):
    rig.ensure_ready()
    holder = {"src": WavSource(wav, realtime=True)}
    pipe = VoicePipeline(rig.ctl, asr, make_source=lambda: holder["src"])
    events = []
    pipe.subscribe(lambda k, d: events.append((k, dict(d), time.perf_counter_ns())))
    before = rig.fx.state()
    assert pipe.start_listening()
    t_end = time.monotonic() + wait_s
    while time.monotonic() < t_end and not pipe.finals:
        time.sleep(0.01)
    while time.monotonic() < t_end and pipe.finals and pipe.last_handle is None:
        time.sleep(0.005)
    res = pipe.last_handle.wait(20) if pipe.last_handle else None
    pipe.close()
    time.sleep(0.25)
    return pipe, res, state_delta(before, rig.fx.state()), events


@pytest.fixture(autouse=True)
def clean(rig):
    rig.prepare()
    yield


def test_synth_wav_is_16k_mono_speech(wavs):
    pcm = read_wav(wavs["apply"])
    assert pcm.dtype == np.float32 and 0.3 * SAMPLE_RATE < len(pcm) < 5 * SAMPLE_RATE and float(np.abs(pcm).max()) > 0.05


def test_recogniser_streams_partials_then_a_final(asr, wavs):
    asr.reset()
    pcm = np.concatenate([read_wav(wavs["menu"]), np.zeros(int(1.5 * SAMPLE_RATE), dtype=np.float32)])
    kinds, final = [], None
    for i in range(0, len(pcm), 1600):
        for ev in asr.feed(pcm[i:i + 1600]):
            kinds.append(ev.kind)
            if ev.kind == "final":
                final = ev
    assert kinds.count("partial") >= 2 and final is not None and kinds.index("partial") < kinds.index("final")
    assert "menu" in final.text and final.why == "endpoint"


def test_spoken_command_becomes_a_verified_action(rig, asr, wavs):
    pipe, res, delta, events = speak(rig, asr, wavs["apply"])
    assert pipe.finals and pipe.finals[-1].text.lower() == "click apply"
    assert res is not None and res.status == "success"
    assert delta == {"buttons.btn_apply": 1}


def test_spoken_menu_command(rig, asr, wavs):
    pipe, res, delta, events = speak(rig, asr, wavs["menu"])
    assert res is not None and res.status == "success" and delta == {"compact": True}


def test_nothing_is_dispatched_from_a_partial(rig, asr, wavs):
    seq0 = rig.log.seq
    pipe, res, delta, events = speak(rig, asr, wavs["apply"])
    t_final = pipe.finals[-1].t_wall_ns
    partials = [e for e in events if e[0] == "partial"]
    assert partials, "the recogniser should have shown its working"
    assert all(r["t_ns"] >= t_final for r in rig.log.find("dispatch_begin", seq0))
    assert all(r["t_ns"] >= t_final for r in rig.log.find("intent", seq0))


def test_switching_the_mic_off_mid_sentence_discards_what_was_heard(rig, asr, wavs):
    rig.ensure_ready()
    holder = {"src": WavSource(wavs["long"], realtime=True)}
    pipe = VoicePipeline(rig.ctl, asr, make_source=lambda: holder["src"])
    partials = []
    pipe.subscribe(lambda k, d: partials.append(d.get("text")) if k == "partial" else None)
    before, seq0 = rig.fx.state(), rig.log.seq
    pipe.start_listening()
    t_end = time.monotonic() + 8
    while time.monotonic() < t_end and len(partials) < 2:
        time.sleep(0.01)
    pipe.stop_listening(flush=False)
    time.sleep(0.5)
    pipe.close()
    assert len(partials) >= 2
    assert not rig.log.find("intent", seq0) and state_delta(before, rig.fx.state()) == {}
    assert rig.ctl.sm.state is S.READY


def test_mic_is_only_open_while_listening_and_stop_closes_it(rig, asr, wavs):
    rig.ensure_ready()
    src = WavSource(wavs["long"], realtime=True)
    pipe = VoicePipeline(rig.ctl, asr, make_source=lambda: src)
    assert not pipe.listening and rig.ctl.sm.state is S.READY
    pipe.start_listening()
    assert pipe.listening and rig.ctl.sm.state is S.LISTENING and src.active
    rig.ctl.stop("test")
    time.sleep(0.5)
    assert not pipe.listening and not src.active and rig.ctl.sm.state is S.PAUSED
    assert not pipe.start_listening()         # and it can't be reopened while paused
    pipe.close()


def test_no_microphone_is_an_error_message_not_a_crash(rig, asr):
    rig.ensure_ready()

    class NoMic:
        def start(self):
            raise AudioError("no input device (PermissionError)")

    pipe = VoicePipeline(rig.ctl, asr, make_source=NoMic)
    said = []
    pipe.subscribe(lambda k, d: said.append(d.get("message")) if k == "voice_error" else None)
    assert not pipe.start_listening()
    assert said and "no input device" in said[0] and rig.ctl.sm.state is S.READY
    assert rig.ctl.submit("click Apply").wait(10).status == "success"
    pipe.close()


def test_transcripts_stay_out_of_the_default_log(rig, asr, wavs):
    speak(rig, asr, wavs["menu"])
    rig.log._f.flush()
    text = rig.log.path.read_text(encoding="utf-8")
    assert "compact mode" not in text and "view menu" not in text
    assert '"transcript_len"' in text
