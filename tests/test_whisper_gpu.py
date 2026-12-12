"""Whisper on the GPU with a CPU fallback (fake models, no GPU needed)."""
from pathlib import Path
from types import SimpleNamespace

import pytest

import processor as p


def fake_model_class(fail_on_gpu: str | None = None, fail_load: bool = False):
    """A WhisperModel stand-in. It records every load as (device, compute)."""
    loads = []

    class Model:
        def __init__(self, size, device, compute_type):
            loads.append((device, compute_type))
            if device == "cuda" and fail_load:
                raise RuntimeError("CUDA failed with error out of memory")
            self.device = device

        def transcribe(self, path, **kw):
            def segments():
                if self.device == "cuda" and fail_on_gpu:
                    raise RuntimeError(fail_on_gpu)   # faster-whisper fails while reading
                yield SimpleNamespace(text=f" hello from {self.device} ")
            return segments(), SimpleNamespace(language="en")
    return Model, loads


@pytest.fixture
def gpu(monkeypatch):
    monkeypatch.setattr(p, "has_audio", lambda v: True)
    monkeypatch.setattr(p, "WHISPER_DEVICE", "auto")
    monkeypatch.setattr(p, "_gpu_failed", False)
    monkeypatch.setattr(p, "_whisper", None)
    monkeypatch.setattr(p, "whisper_on", "cpu")
    monkeypatch.setattr(p, "_add_cuda_dlls", lambda: None)
    monkeypatch.setitem(__import__("sys").modules, "ctranslate2",
                        SimpleNamespace(get_cuda_device_count=lambda: 1))

    def use(**kw):
        model, loads = fake_model_class(**kw)
        monkeypatch.setattr(p, "WhisperModel", model)
        return loads
    return use


def test_gpu_used_with_float16_and_freed_after(gpu):
    loads = gpu()
    assert p.transcribe(Path("v.mp4")) == ("hello from cuda", "en")
    assert loads == [("cuda", "float16")]
    assert p._whisper is None and p.whisper_on == "cuda"   # memory given back for the AI step


def test_gpu_failure_redoes_on_cpu_and_stays_there(gpu, capsys):
    loads = gpu(fail_on_gpu="Library cublas64_12.dll is not found or cannot be loaded")
    assert p.transcribe(Path("v.mp4")) == ("hello from cpu", "en")
    assert "whisper: gpu failed, using cpu: Library cublas64_12.dll" in capsys.readouterr().out
    assert p.transcribe(Path("v2.mp4")) == ("hello from cpu", "en")
    assert loads == [("cuda", "float16"), ("cpu", "int8")]   # CPU model loaded once, kept
    assert p.whisper_on == "cpu" and p._whisper is not None


def test_gpu_load_failure_falls_back(gpu, capsys):
    loads = gpu(fail_load=True)
    assert p.transcribe(Path("v.mp4")) == ("hello from cpu", "en")
    assert loads == [("cuda", "float16"), ("cpu", "int8")]
    assert "gpu failed, using cpu: CUDA failed with error out of memory" in capsys.readouterr().out


def test_cpu_setting_and_no_gpu_use_int8(gpu, monkeypatch):
    loads = gpu()
    monkeypatch.setattr(p, "WHISPER_DEVICE", "cpu")
    assert p.transcribe(Path("v.mp4")) == ("hello from cpu", "en")
    monkeypatch.setattr(p, "WHISPER_DEVICE", "auto")
    monkeypatch.setitem(__import__("sys").modules, "ctranslate2",
                        SimpleNamespace(get_cuda_device_count=lambda: 0))
    assert p.transcribe(Path("v.mp4")) == ("hello from cpu", "en")
    assert loads == [("cpu", "int8")]


def test_cpu_failure_still_raises(gpu, monkeypatch):
    gpu(fail_on_gpu="boom")
    monkeypatch.setattr(p, "WHISPER_DEVICE", "cpu")
    monkeypatch.setattr(p, "_transcribe", lambda v, m: (_ for _ in ()).throw(ValueError("bad")))
    with pytest.raises(ValueError):
        p.transcribe(Path("v.mp4"))


def test_bad_video_that_fails_on_both_keeps_the_gpu(gpu, monkeypatch):
    gpu()
    monkeypatch.setattr(p, "_transcribe", lambda v, m: (_ for _ in ()).throw(ValueError("bad audio")))
    with pytest.raises(ValueError):
        p.transcribe(Path("v.mp4"))
    assert p._gpu_failed is False and p._use_gpu()


def test_timing_line_shows_device():
    assert p.timing_text({"whisper": 6.2, "device": "gpu", "ocr": 5, "ai": 15}) == \
        "26s (listen 6 gpu · read screen 5 · AI 15)"
