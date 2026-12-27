"""Restrict candidate cleanup to audio issued by this server instance."""

import hashlib
import hmac
import json
import logging
import secrets
import shutil
from dataclasses import replace
from pathlib import Path
from threading import Lock

from ..outputs.paths import audio_url


class CandidateStore:
    def __init__(self, root: Path, secret_path: Path | None = None):
        self.root = root.resolve()
        self._secret = secrets.token_bytes(32)
        if secret_path is not None:
            secret_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with secret_path.open("xb") as stream:
                    stream.write(self._secret)
            except FileExistsError:
                self._secret = secret_path.read_bytes()
            if len(self._secret) != 32:
                raise ValueError("候选版本签名密钥损坏，请恢复本地状态文件。")
        self._lock = Lock()

    def token(self, path: str) -> str:
        relative = Path(path).resolve().relative_to(self.root).as_posix()
        signature = hmac.new(self._secret, relative.encode(), hashlib.sha256).hexdigest()
        return signature + ":" + relative

    def resolve(self, token: str) -> Path:
        signature, separator, relative = token.partition(":")
        expected = hmac.new(self._secret, relative.encode(), hashlib.sha256).hexdigest()
        if not separator or not hmac.compare_digest(signature, expected):
            raise ValueError("候选版本已失效，请重新生成后再筛选。")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path.suffix != ".wav":
            raise ValueError("无效的候选音频路径。")
        return path

    def collect_generation(self, result, directory, line_numbers):
        """Publish a retry into its batch before retiring the staging files."""
        with self._lock:
            metadata_path = directory / "metadata.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            stage = Path(result.output_dir)
            stage_meta = stage / "metadata.json"
            retry_reference = (json.loads(stage_meta.read_text(encoding="utf8")).get("reference_audio")
                               if stage_meta.is_file() else None)
            published = []
            reference_target = None
            analyses = {entry.index: vars(entry) for entry in result.emotion_analyses}
            index = max((entry["index"] for entry in metadata["items"]), default=0)
            try:
                for item, line in zip(result.items, line_numbers, strict=True):
                    counters = metadata.setdefault("next_versions", {})
                    version = counters.get(str(line), 2)
                    while True:
                        destination = directory / f"line_{line:03}_v{version}.wav"
                        try:
                            with destination.open('xb') as output:
                                try:
                                    with Path(item.path).open('rb') as source:
                                        shutil.copyfileobj(source, output)
                                except Exception:
                                    output.close()
                                    destination.unlink()
                                    raise
                            break
                        except FileExistsError:
                            version += 1
                    counters[str(line)] = version + 1
                    published.append(replace(item, filename=destination.name, path=str(destination),
                                             url=audio_url(self.root, destination)))
                    index += 1
                    metadata["items"].append(dict(vars(published[-1]), index=index, line_index=line))
                    if retry_reference is not None:
                        metadata["items"][-1]["reference_audio"] = retry_reference
                    if item.index in analyses:
                        metadata.setdefault("emotion_analyses", []).append(dict(analyses[item.index], index=index))
                reference = stage / "design_reference.wav"
                if reference.is_file():
                    reference_target = directory / f"design_reference_{secrets.token_hex(12)}.wav"
                    reference.replace(reference_target)
                    for entry in metadata["items"][-len(published):]:
                        entry["reference_audio"] = str(reference_target)
                temporary = metadata_path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(metadata_path)
            except Exception:
                if reference_target is not None and reference_target.is_file():
                    reference_target.replace(stage / "design_reference.wav")
                for item in published:
                    Path(item.path).unlink()
                raise
            try:
                for item in result.items:
                    Path(item.path).unlink()
                (stage / "metadata.json").unlink()
                stage.rmdir()
            except OSError:
                logging.getLogger(__name__).warning("Published batch, could not clean staging directory %s", stage, exc_info=True)
            return replace(result, output_dir=str(directory), items=published)

    def retain(self, groups: list[dict]) -> int:
        with self._lock:
            return self._retain(groups)

    def _retain(self, groups: list[dict]) -> int:
        keep = set()
        discard = set()
        for group in groups:
            keep.add(self.resolve(group["selected"]))
            discard.update(self.resolve(token) for token in group["discard"])
        if keep & discard:
            raise ValueError("选中的版本不能同时被删除。")
        if any(not path.is_file() for path in keep):
            raise ValueError("选中的音频文件不存在，未清理任何候选版本。")

        # Validate every path and metadata document before deleting any audio.
        updates = {}
        for directory in {path.parent for path in discard}:
            metadata_path = directory / "metadata.json"
            if metadata_path.is_symlink():
                raise ValueError("无效的音频元数据路径。")
            if metadata_path.exists():
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                removed_names = {path.name for path in discard if path.parent == directory}
                removed_indices = {item["index"] for item in metadata["items"] if item["filename"] in removed_names}
                metadata["items"] = [item for item in metadata["items"] if item["filename"] not in removed_names]
                if "emotion_analyses" in metadata:
                    metadata["emotion_analyses"] = [item for item in metadata["emotion_analyses"] if item["index"] not in removed_indices]
                updates[metadata_path] = metadata
        for path in discard:
            path.unlink(missing_ok=True)
        for path, metadata in updates.items():
            temporary = path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(path)
        return len(discard)
