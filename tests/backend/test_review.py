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


def test_critical_content_beats_similarity():
    from simplettsworkflow.generation.review_text import analyze
    result = analyze("明天上午九点之前请大家务必不要打开这扇门", "明天上午九点之前请大家务必要打开这扇门")
    assert result.score > 90 and result.critical
    assert analyze("金额3.5元", "金额35元").critical
    assert analyze("I don't want to leave", "I want to leave").critical
    assert analyze("他已经来了", "她已经来了").score == 100
    assert analyze("We can't go", "we can not go").score == 100
    assert analyze("I heard it here", "I heard it hear").score == 100
    assert analyze("我想……我想回家", "我想我想回家").issues == []
    assert "重复" in analyze("我想回家", "我想我想回家").issues[0]
    assert "重复" in analyze("I love you", "I I love you").issues[0]


def test_review_pronunciation_dictionary(tmp_path, monkeypatch):
    from simplettsworkflow.generation import review_text
    path = tmp_path / "review-dictionary.json"
    monkeypatch.setattr(review_text, "DICTIONARY", path)
    path.write_text('{"Alice":["爱丽丝"],"Simple TTS":["simple t t s"]}', encoding="utf8")
    assert review_text.analyze("Alice 使用 Simple TTS", "爱丽丝使用 simple t t s").score == 100
    assert review_text.analyze("Alice 在家", "小王在家").critical


def test_review_expression_categories(tmp_path, monkeypatch):
    from simplettsworkflow.generation.review_text import analyze
    assert analyze("Hahaha!", "ha ha").category == "笑声"
    assert analyze("哈哈哈", "").category == "笑声"
    assert analyze("Ohhhh, really?", "Oh, really").category == "混合台词"
    assert analyze("Ohhhh!", "Oh, really").issues
    assert analyze("Nooooo!", "no").score == 100
    path = tmp_path / "oh.wav"
    monkeypatch.setattr(review, "transcribe", lambda *_: "Oh!")
    for n, status in [(8000, "pass"), (3000, "check")]:
        sf.write(path, np.r_[np.sin(np.arange(n)*0.1)*0.5, np.zeros(3200)], 16000)
        report = review.review(path, "ohhhh!")
        assert report["status"] == status and report["score"] is None
        assert report["voiced_seconds"] < report["seconds"]


def test_cut_and_copied_audio(tmp_path, monkeypatch):
    path = tmp_path / "clip.wav"
    rng = np.random.default_rng(13)
    clip = rng.uniform(-1, 1, 16000) * np.linspace(0.05, 0.7, 16000)
    clip[-640:] *= np.repeat([0.5, 0.8, 0.6, 1], 160)
    clip[-1] = 0.4
    sf.write(path, clip, 16000)
    monkeypatch.setattr(review, "transcribe", lambda *_: "please come")
    report = review.review(path, "please come home")
    assert report["status"] == "error" and any("截断" in m for m in report["issues"])
    sf.write(path, np.r_[clip, clip, np.zeros(1600)], 16000)
    report = review.review(path, "please come")
    assert any("波形重复" in m for m in report["issues"])
    assert not any("截断" in m for m in report["issues"])


def test_voice_match_and_timed_review(tmp_path, monkeypatch):
    import json
    from simplettsworkflow.generation import speaker
    path = tmp_path / "line.wav"
    ref = tmp_path / "ref.wav"
    sf.write(path, np.r_[np.sin(np.arange(32000)*0.1)*0.5, np.zeros(1600)], 16000)
    ref.write_bytes(path.read_bytes())
    meta = dict(reference_audio="", items=[dict(filename=path.name, reference_audio=str(ref))])
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    monkeypatch.setattr(speaker, "embedding", lambda p: np.array([1., 0.]) if p == ref else np.array([0., 1.]))
    monkeypatch.setattr(review, "transcribe", lambda *_: ("we leave", [0.1, 1.3]))
    result = review.review(path, "we never leave")
    assert result["speaker"]["similarity"] == 0
    assert result["markers"] == [{"label": "文字差异", "time": 1.3}]
    assert "note" in speaker.match_take(path, "语气词")
    ref.unlink()
    assert "note" in speaker.match_take(path, "普通台词")


def test_short_recording_skips_model_and_match_endpoint_is_local(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from simplettsworkflow import app
    from simplettsworkflow.generation import speaker
    path = tmp_path / "short.wav"
    sf.write(path, np.ones(1600)*0.1, 16000)
    monkeypatch.setattr(speaker, "extractor", lambda: None)
    assert speaker.embedding(path) is None
    api = TestClient(app.app, base_url="http://localhost", client=("127.0.0.1", 8001))
    files = {"audio": ("sample.wav", path.read_bytes())}
    assert api.post("/api/voice-presets/match", files=files).status_code == 403
    response = api.post("/api/voice-presets/match", files=files, headers={"X-Folder-Picker": "1"})
    assert response.status_code == 400 and "有效语音不足" in response.json()["detail"]
