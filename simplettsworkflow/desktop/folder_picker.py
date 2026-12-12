import os
from pathlib import Path


ASSET_TYPES = {
    "gpt_weights": ("GPT 权重", (".ckpt",)),
    "sovits_weights": ("SoVITS 权重", (".pth",)),
    "ref_audio_path": ("参考音频", (".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aac")),
}


def choose_folder() -> Path | None:
    return choose_asset(None)


def choose_asset(asset: str | None) -> Path | None:
    label, extensions = ASSET_TYPES[asset] if asset else ("文件夹", ())
    title = "选择" + label
    if os.name == "nt":
        from .windows_picker import choose
        return choose(title, extensions, asset or "folder")

    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        if extensions:
            value = filedialog.askopenfilename(parent=root, title=title, filetypes=[
                (label, " ".join("*" + ext for ext in extensions)),
            ])
        else:
            value = filedialog.askdirectory(parent=root, title=title, mustexist=True)
        return Path(value) if value else None
    finally:
        root.destroy()


def folder_files(folder: Path) -> dict[str, list[str]]:
    files = {"gpt_weights": [], "sovits_weights": [], "ref_audio_path": []}
    fields = {ext: key for key, (_, extensions) in ASSET_TYPES.items() for ext in extensions}
    for directory, subdirs, names in folder.walk():
        subdirs[:] = [name for name in subdirs if not (directory / name).is_junction()]
        for name in names:
            file = directory / name
            field = fields.get(file.suffix.lower())
            if field and file.is_file():
                files[field].append(str(file.relative_to(folder)))
    return {field: sorted(paths, key=str.casefold) for field, paths in files.items()}
