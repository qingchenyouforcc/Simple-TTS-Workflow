from __future__ import annotations

import logging
import multiprocessing
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import cache
from importlib.metadata import distribution
from io import BytesIO
from pathlib import Path
from threading import Lock
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import soundfile as sf
from filelock import FileLock

from .model_download import resolve_huggingface_file
from ..generation.progress import report
from ..settings import BASE_DIR


LANGUAGES = {"auto": "自动识别", "zh": "中文", "yue": "粤语", "en": "English", "ja": "日本語", "ko": "한국어"}
RUNTIME_DIR = BASE_DIR / "models" / "gpt-sovits-v2"
MODEL_REPO = "XXXXRT/GPT-SoVITS-Pretrained"
MODEL_REVISION = "0c47645e02a7bc3688d7b263b0042c81e3cd82cd"
G2PW_REVISION = "57112a7c10b49c26a171800cf4af04d32a41d5de"
GPT_WEIGHT = "gsv-v2final-pretrained/s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt"
SOVITS_WEIGHT = "gsv-v2final-pretrained/s2G2333k.pth"
BERT = "chinese-roberta-wwm-ext-large"
HUBERT = "chinese-hubert-base"
_pool: ProcessPoolExecutor | None = None
_pool_weights = None
_pool_lock = Lock()


def local_file(value: str, extensions: tuple[str, ...]) -> Path | None:
    name = value.strip().strip('"')
    if not name:
        return None
    path = Path(name).expanduser()
    if not path.is_absolute() or path.suffix.lower() not in extensions or not path.is_file():
        raise ValueError(f"请选择存在的 {' / '.join(extensions)} 文件，并填写完整路径：{name}")
    return path.resolve()


def _prepare_assets(gpt: Path | None, sovits: Path | None) -> Path:
    root = RUNTIME_DIR / "GPT_SoVITS"
    g2pw_dir = root / "text" / "G2PWModel"
    g2pw_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(str(RUNTIME_DIR / "prepare.lock")):
        for filename in (None if gpt else GPT_WEIGHT, None if sovits else SOVITS_WEIGHT,
                         f"{BERT}/config.json", f"{BERT}/tokenizer.json",
                         f"{BERT}/pytorch_model.bin", f"{HUBERT}/config.json",
                         f"{HUBERT}/pytorch_model.bin", f"{HUBERT}/preprocessor_config.json"):
            if filename is None:
                continue
            path = "pretrained_models/" + filename
            if not (root / path).is_file():
                resolve_huggingface_file(MODEL_REPO, path, revision=MODEL_REVISION, local_dir=root)
        if not (g2pw_dir / "g2pw.pth").is_file():
            resolve_huggingface_file("baicai1145/g2pw", "g2pw.pth", revision=G2PW_REVISION, local_dir=g2pw_dir)
        dictionaries = distribution("g2pw").locate_file("g2pw")
        defaults = distribution("gpt-sovits-cpufast").locate_file("GPT_SoVITS/text/G2PWModel")
        for source in (defaults / "config.py", defaults / "MONOPHONIC_CHARS.txt", defaults / "POLYPHONIC_CHARS.txt",
                       dictionaries / "bopomofo_to_pinyin_wo_tune_dict.json", dictionaries / "char_bopomofo_dict.json"):
            target = g2pw_dir / source.name
            if not target.exists():
                shutil.copyfile(source, target.with_suffix(".tmp"))
                target.with_suffix(".tmp").replace(target)
        if not (RUNTIME_DIR / "nltk_data").is_dir():
            archive = resolve_huggingface_file(MODEL_REPO, "nltk_data.zip", revision=MODEL_REVISION)
            with TemporaryDirectory(dir=RUNTIME_DIR) as staging, ZipFile(archive) as data:
                for name in ("corpora/cmudict.zip", *(
                    f"taggers/averaged_perceptron_tagger_eng/averaged_perceptron_tagger_eng.{kind}.json"
                    for kind in ("classes", "tagdict", "weights")
                )):
                    data.extract("nltk_data/" + name, staging)
                (Path(staging) / "nltk_data").rename(RUNTIME_DIR / "nltk_data")
    return root / "pretrained_models"


@cache
def _load_pipeline(gpt: Path | None, sovits: Path | None):
    # The engine changes cwd and uses generic module names such as "text".
    # Its single spawned worker owns that state and the reference-prompt cache.
    from gpt_sovits_cpufast.runtime import configure_runtime
    import torch

    models = RUNTIME_DIR / "GPT_SoVITS/pretrained_models"
    os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = "1"
    os.environ["GPT_SOVITS_DATA_DIR"] = str(RUNTIME_DIR)
    os.environ["bert_path"] = str(models / BERT)
    configure_runtime()
    import nltk

    nltk.data.path.insert(0, str(RUNTIME_DIR / "nltk_data"))
    from TTS_infer_pack.TTS import TTS, TTS_Config
    from GPT_SoVITS.utils import HParams

    # Fine-tuned V2 checkpoints can store the upstream config object under
    # its original import path. Keep weights-only loading in the worker.
    torch.serialization.add_safe_globals([(HParams, "utils.HParams")])

    cuda = torch.cuda.is_available()
    class LocalTTS(TTS):
        def init_t2s_weights(self, weights_path):
            super().init_t2s_weights(weights_path)
            if cuda:
                # CPUFast builds these unregistered attention tensors before
                # moving its module. Rebuild them on the final device/dtype.
                weights = torch.load(weights_path, map_location="cpu", weights_only=True)["weight"]
                self.t2s_model.model.rebuild_t2s_transformer_from_state_dict(weights, prefix="model.")

    return LocalTTS(TTS_Config({"custom": {
        "version": "v2", "device": "cuda" if cuda else "cpu", "is_half": cuda,
        "t2s_weights_path": str(gpt or models / GPT_WEIGHT), "vits_weights_path": str(sovits or models / SOVITS_WEIGHT),
        "bert_base_path": str(models / BERT), "cnhuhbert_base_path": str(models / HUBERT),
    }}))


def _render(text: str, text_lang: str, reference: Path, prompt: str, prompt_lang: str,
            gpt: Path | None, sovits: Path | None) -> bytes:
    pipeline = _load_pipeline(gpt, sovits)
    # Exhaust the generator: the engine can yield silence before raising an inference error.
    chunks = list(pipeline.run({
        "text": text, "text_lang": text_lang, "ref_audio_path": str(reference),
        "prompt_text": prompt, "prompt_lang": prompt_lang, "text_split_method": "cut5",
        "return_fragment": False,
    }))
    if len(chunks) != 1 or not len(chunks[0][1]):
        raise RuntimeError("GPT-SoVITS V2 未生成完整音频。")
    rate, samples = chunks[0]
    audio = BytesIO()
    sf.write(audio, samples, rate, format="WAV")
    return audio.getvalue()


def synthesize(text: str, text_lang: str, reference: Path, prompt: str, prompt_lang: str,
               gpt: Path | None = None, sovits: Path | None = None) -> bytes:
    global _pool, _pool_weights
    weights = tuple((p, p.stat().st_mtime_ns) if p else None for p in (gpt, sovits))
    with _pool_lock:
        if _pool is not None and weights != _pool_weights:
            _pool.shutdown()
            _pool = None
        if _pool is None:
            # Keep downloads in the request context, model imports in the child.
            report("准备 GPT-SoVITS V2 资源")
            _prepare_assets(gpt, sovits)
            report("加载 GPT-SoVITS V2")
            logging.getLogger(__name__).info("Starting local GPT-SoVITS V2 inference worker")
            os.environ.setdefault("PYTHONUTF8", "1")
            _pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
            _pool_weights = weights
        try:
            return _pool.submit(_render, text, text_lang, reference.resolve(), prompt, prompt_lang, gpt, sovits).result()
        except BrokenProcessPool:
            _pool.shutdown(wait=False, cancel_futures=True)
            _pool = None
            raise RuntimeError("GPT-SoVITS V2 推理进程意外退出，请检查可用内存后重试。") from None
