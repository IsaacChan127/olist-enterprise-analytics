import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from olist import download


class DownloadTests(unittest.TestCase):
    def test_cache_is_verified_and_never_overwritten(self):
        payload = b"product_id\\np1\\n"
        archive = io.BytesIO()
        with ZipFile(archive, "w") as z:
            z.writestr("products.csv", payload)
        archive.seek(0)
        manifest = {"products.csv": hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as tmp, patch.object(download, "EXPECTED", manifest), \
                patch.object(download, "urlopen", return_value=archive) as request:
            folder = Path(tmp) / "cache"
            download.download(folder)
            self.assertEqual(download.download(folder), folder)
            path = folder / "products.csv"
            path.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                download.download(folder)
            self.assertEqual(path.read_bytes(), b"changed")
            request.assert_called_once()
