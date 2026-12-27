"""Files explicitly registered for local dubbing, including private role audio."""
from pathlib import Path

from .characters import character_root, list_characters, read_character
from .sovits import list_presets
from .voice import load_voice_presets


def registered_assets(database, voices, v2_root):
    files = {voice.audio_path.resolve() for voice in load_voice_presets(voices)}
    options = list(list_presets(v2_root))
    for role in list_characters(database):
        if role.get("filename"):
            record = read_character(character_root(database), role["id"])
            if record and record[1]:
                files.add(record[1].resolve())
        if role["engine"] == "gpt_sovits_v2":
            options.append(role["options"])
    for opts in options:
        for key in ("ref_audio_path", "gpt_weights", "sovits_weights"):
            name = opts.get(key, "").strip().strip('"')
            if name:
                files.add(Path(name).expanduser().resolve())
    return files
