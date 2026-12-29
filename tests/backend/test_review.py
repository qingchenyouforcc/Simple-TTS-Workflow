import numpy as np
import soundfile as sf

from simplettsworkflow.engines.interjections import spoken, stretch
from simplettsworkflow.review import service as review, speaker, text as review_text
from simplettsworkflow.review.text import analyze, compare


def test_interjections_are_bounded_and_do_not_slow_sentences():
    assert spoken("Ohhhh,你好啊！ ahhh uhhh hmmmm mmmm") == "Oh,你好啊！ Ah Uh Hmm Mm"
    assert spoken("Ohio, John, ahoy, oh, hmm, 3mm") == "Ohio, John, ahoy, oh, hmm, 3mm"
    wav = np.sin(2 * np.pi * 220 * np.arange(24000) / 24000).astype("float32")
    assert stretch("ohhhh, hi!", wav, 24000) is wav
    longer = stretch("ohhhh!", wav, 24000)
    assert 1.4 < len(longer) / len(wav) < 1.55
    assert abs(np.argmax(abs(np.fft.rfft(longer))) * 24000 / len(longer) - 220) < 2


def test_review_text():
    assert compare("ohhhh，2026年100块钱！", "噢，二零二六年一百块钱") == (100, [])
    assert compare("ohhhh!", "")[0] is None
    assert compare("我独自走在路上", "我走在路上")[1] == ["疑似漏读「独自」"]
    assert compare("他走了", "他他走了")[1] == ["疑似多读「他」"]


def test_review_signal(tmp_path, monkeypatch):
    path = tmp_path / "audio.wav"
    assert review.review(path, "hi")["status"] == "error"
    silence = np.zeros(40000)
    sf.write(path, silence, 16000)
    assert review.review(path, "ohhhh")["status"] == "error"
    wave = np.sin(np.arange(8000) * 0.1) * 0.5
    sf.write(path, np.concatenate([wave, silence, wave]), 16000)
    monkeypatch.setattr(review, "transcribe", lambda samples, rate: ("Hi!", []))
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
    monkeypatch.setattr(review, "transcribe", lambda samples, rate: ("Hi!", []))
    data = dict(candidate_id=store.token(str(path)), text="hi")
    result = client.post("/api/results/review", json=data).json()
    assert result["status"] == "pass" and result["action"] == "accept"
    assert result["issues"] == result["findings"] == []
    data["candidate_id"] = str(path)
    assert client.post("/api/results/review", json=data).status_code == 400


def test_critical_content_beats_similarity():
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
    path = tmp_path / "review-dictionary.json"
    monkeypatch.setattr(review_text, "DICTIONARY", path)
    path.write_text('{"Alice":["爱丽丝"],"Simple TTS":["simple t t s"]}', encoding="utf8")
    assert review_text.analyze("Alice 使用 Simple TTS", "爱丽丝使用 simple t t s").score == 100
    assert review_text.analyze("Alice 在家", "小王在家").critical


def test_review_expression_categories(tmp_path, monkeypatch):
    assert analyze("Hahaha!", "ha ha").category == "笑声"
    assert analyze("哈哈哈", "").category == "笑声"
    assert analyze("Ohhhh, really?", "Oh, really").category == "混合台词"
    assert analyze("Ohhhh!", "Oh, really").issues
    assert analyze("Nooooo!", "no").score == 100
    path = tmp_path / "oh.wav"
    monkeypatch.setattr(review, "transcribe", lambda *_: ("Oh!", []))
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
    monkeypatch.setattr(review, "transcribe", lambda *_: ("please come", []))
    report = review.review(path, "please come home")
    assert report["status"] == "error" and any("截断" in m for m in report["issues"])
    assert report["action"] == "retry"
    sf.write(path, np.r_[clip, clip, np.zeros(1600)], 16000)
    report = review.review(path, "please come")
    assert any("波形重复" in m for m in report["issues"])
    assert report["action"] == "retry"
    assert not any("截断" in m for m in report["issues"])


def test_voice_match_and_timed_review(tmp_path, monkeypatch):
    import json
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
    path = tmp_path / "short.wav"
    sf.write(path, np.ones(1600)*0.1, 16000)
    monkeypatch.setattr(speaker, "extractor", lambda: None)
    assert speaker.embedding(path) is None
    api = TestClient(app.app, base_url="http://localhost", client=("127.0.0.1", 8001))
    files = {"audio": ("sample.wav", path.read_bytes())}
    assert api.post("/api/voice-presets/match", files=files).status_code == 403
    response = api.post("/api/voice-presets/match", files=files, headers={"X-Folder-Picker": "1"})
    assert response.status_code == 400 and "有效语音不足" in response.json()["detail"]


def test_english_short_lines_and_important_tokens(tmp_path, monkeypatch):
    path = tmp_path / "dictionary.json"
    monkeypatch.setattr(review_text, "DICTIONARY", path)
    for original, heard in [
        ("I’m ready", "I am ready"), ("You're right!", "You are right."),
        ("Let's go", "lets go"), ("We've met", "we have met"),
        ("15 dollars", "fifteen dollars"), ("Room 21", "room twenty-one"),
    ]:
        assert compare(original, heard) == (100, [])
    for original, heard in [("Oh, wait!", "Ah, wait!"), ("hello", "yellow")]:
        result = analyze(original, heard)
        assert result.issues and not result.critical
    assert analyze("I can't", "I can").critical
    assert analyze("no", "go").critical
    assert analyze("15 dollars", "fifty dollars").critical
    assert analyze("别", "也").critical
    path.write_text('{"Alice": [], "Simple TTS": ["simple t t s"]}', encoding="utf8")
    assert analyze("Alice", "Ellis").critical
    assert analyze("I am here now", "I'm there now").positions == (1,)
    assert analyze("Simple TTS starts", "simple t t s stops").positions == (4,)


def test_policy_verifies_text_but_does_not_retry_uncertain_audio(tmp_path, monkeypatch):
    path = tmp_path / "clip.wav"
    sf.write(path, np.r_[np.sin(np.arange(16000)*0.1)*0.5, np.zeros(1600)], 16000)
    transcripts = iter(["I can go", "I can go", "I can go", "I cannot go", "yellow", "hello"])
    monkeypatch.setattr(review, "transcribe", lambda *_: (next(transcripts), []))
    first = review.review(path, "I can't go")
    assert first["status"] == "error" and first["action"] == "retry"
    assert first["verified"] and first["retry_signature"]
    assert first["findings"][0]["code"] == "key"
    second = review.review(path, "I can't go")
    assert second["action"] == "listen" and not second["verified"]
    third = review.review(path, "hello")
    assert third["status"] == "check" and third["action"] == "listen"
    monkeypatch.setattr(review, "match_take", lambda *_: {"similarity": 0.2})
    assert review.review(path, "hello")["action"] == "listen"
    sf.write(path, np.zeros(4000), 16000)
    assert review.review(path, "hello")["action"] == "retry"
    assert review.review(tmp_path / "absent.wav", "hello")["action"] == "listen"


def test_reference_cache_invalidates_on_size_or_modified_time(tmp_path, monkeypatch):
    import os
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"aaa")
    calls = []

    def extract(path):
        calls.append(path)
        return path.read_bytes()

    monkeypatch.setattr(speaker, "embedding", extract)
    assert speaker.reference_embedding(ref) == speaker.reference_embedding(ref) == b"aaa"
    stamp = ref.stat().st_mtime_ns
    ref.write_bytes(b"bbb")
    os.utime(ref, ns=(stamp, stamp + 2_000_000_000))
    assert speaker.reference_embedding(ref) == b"bbb"
    ref.write_bytes(b"cccc")
    os.utime(ref, ns=(stamp, stamp + 2_000_000_000))
    assert speaker.reference_embedding(ref) == b"cccc"
    assert len(calls) == 3


def test_asr_failure_requests_review_only(tmp_path, monkeypatch):
    path = tmp_path / "clip.wav"
    sf.write(path, np.full(4000, 0.1), 16000)

    def unavailable(*args):
        raise RuntimeError("offline")

    monkeypatch.setattr(review, "transcribe", unavailable)
    report = review.review(path, "Hello")
    assert report["status"] == "unavailable"
    assert report["action"] == "retry_review"
    assert report["findings"][0]["code"] == "asr"


def test_preset_matching_reuses_reference_but_not_query(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from simplettsworkflow import app

    path = tmp_path / "reference.wav"
    path.write_bytes(b"ref")
    calls = []

    def embed(source):
        calls.append(source == path)
        return np.array([0.0, 1.0])

    monkeypatch.setattr(speaker, "embedding", embed)
    monkeypatch.setattr(app, "load_voice_presets", lambda _: [SimpleNamespace(name="A", audio_path=path)])
    client = TestClient(app.app, base_url="http://localhost", client=("127.0.0.1", 8001))
    for _ in range(2):
        response = client.post("/api/voice-presets/match", files={"audio": ("sample.wav", b"sample")},
                               headers={"X-Folder-Picker": "1"})
        assert response.json() == [{"name": "A", "similarity": 1.0}]
    assert calls == [False, True, False]
