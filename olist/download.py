"""Reproduce the reviewed public Kaggle snapshot and verify extracted bytes."""
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

URL = 'https://api.kaggle.com/v1/datasets/download/olistbr/brazilian-ecommerce'
EXPECTED = json.loads(Path(__file__).with_name("snapshot.json").read_text())


def verify(folder):
    if {p.name for p in folder.iterdir()} != set(EXPECTED):
        raise ValueError(f"Unexpected files in {folder}. Use a clean snapshot directory.")
    for name, digest in EXPECTED.items():
        path = folder / name
        with path.open("rb") as stream:
            if path.is_symlink() or hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Checksum changed for {name}. Review the source before updating.")


def download(folder):
    if folder.exists():
        verify(folder)
        return folder
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        archive = Path(tmp) / "olist.zip"
        with urlopen(URL, timeout=90) as src, archive.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        staged = Path(tmp) / "snapshot"
        staged.mkdir()
        with zipfile.ZipFile(archive) as z:
            for name in EXPECTED:
                if z.getinfo(name).file_size > 200_000_000:
                    raise ValueError("Unexpected snapshot size")
                with z.open(name) as src, (staged / name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        verify(staged)
        staged.rename(folder)
    return folder
