import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

BATCH = re.compile(r"\d{8}-\d{6}-[0-9a-f]{8}")


def audio_url(root: Path, path: Path) -> str:
    return "/outputs/" + quote(path.relative_to(root).as_posix())


def direct(path: Path) -> bool:
    return not path.is_symlink() and not path.is_junction()


@dataclass(frozen=True)
class RoleOutput:
    name: str
    batch: str = ""

    def __post_init__(self):
        if not self.name.strip() or len(self.name) > 64:
            raise ValueError("角色名应为 1 至 64 个字符。")
        if self.batch and not BATCH.fullmatch(self.batch):
            raise ValueError("输出批次编号无效。")

    def create(self, root: Path) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        if self.batch:
            parent = root / self.batch
            if not direct(parent) or not parent.is_dir():
                raise ValueError("输出批次不存在。")
        else:
            parent = root / (datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4))
            parent.mkdir()
        slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.name).strip(" .") or "角色"
        for number in range(len(list(parent.iterdir())) + 1, 10001):
            folder = parent / f"{number:02}_{slug}"
            try:
                folder.mkdir()
                return folder
            except FileExistsError:
                continue
        raise ValueError("当前批次的角色目录已满。")
