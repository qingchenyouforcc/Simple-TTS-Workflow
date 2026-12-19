import numpy as np
import soundfile as sf

from simplettsworkflow.engines.interjections import spoken, stretch
from simplettsworkflow.generation import review


def test_interjections_are_bounded_and_do_not_slow_sentences():
    assert spoken("Ohhhh,你好啊！ ahhh uhhh hmmmm mmmm") == "Oh,你好啊！ Ah Uh Hmm Mm"
    assert spoken("Ohio, John, ahoy, oh, hmm, 3mm") == "Ohio, John, ahoy, oh, hmm, 3mm"
    wav = np.sin(2 * np.pi * 220 * np.arange(24000) / 24000).astype("float32")
    assert stretch("ohhhh, hi!", wav, 24000) is wav
    longer = stretch("ohhhh!", wav, 24000)
    assert 1.4 < len(longer) / len(wav) < 1.55
    assert abs(np.argmax(abs(np.fft.rfft(longer))) * 24000 / len(longer) - 220) < 2


def test_review_text():
    assert review.compare("ohhhh，2026年100块钱！", "噢，二零二六年一百块钱") == (100, [])
    assert review.compare("ohhhh!", "")[0] is None
    assert review.compare("我独自走在路上", "我走在路上")[1] == ["疑似漏读「独自」"]
    assert review.compare("他走了", "他他走了")[1] == ["疑似多读「他」"]


def test_review_signal(tmp_path, monkeypatch):
    path = tmp_path / "audio.wav"
    assert review.review(path, "hi")["status"] == "error"
    silence = np.zeros(40000)
    sf.write(path, silence, 16000)
    assert review.review(path, "ohhhh")["status"] == "error"
    wave = np.sin(np.arange(8000) * 0.1) * 0.5
    sf.write(path, np.concatenate([wave, silence, wave]), 16000)
    monkeypatch.setattr(review, "transcribe", lambda samples, rate: "Hi!")
    report = review.review(path, "hi")
    assert report["status"] == "check" and "停顿" in report["issues"][0]


def test_review_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from simplettsworkflow import app
    from simplettsworkflow.generation.candidates import CandidateStore

    store = CandidateStore(tmp_path)
    monkeypatch.setattr(app, "candidate_store", store)
    client = TestClient(app.app)
    path = tmp_path / "candidate.wav"
    sf.write(path, np.sin(np.arange(8000) * 0.1) * 0.5, 16000)
    monkeypatch.setattr(review, "transcribe", lambda samples, rate: "Hi!")
    data = dict(candidate_id=store.token(str(path)), text="hi")
    assert client.post("/api/results/review", json=data).json()["status"] == "pass"
    data["candidate_id"] = str(path)
    assert client.post("/api/results/review", json=data).status_code == 400
