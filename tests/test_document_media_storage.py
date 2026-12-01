"""Executable Linux storage regressions; no Django/database is needed."""
import importlib.util
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("prepare_document_media", Path(__file__).resolve().parents[1] / "scripts/prepare-document-media.py")
storage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(storage)


@unittest.skipUnless(os.name == "posix", "Private media permissions are enforced on Linux")
class DocumentMediaTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "Cross-service test needs an isolated root test container")
    def test_legacy_permissions_block_upload_then_repair_allows_private_cross_service_access(self):
        def actor(uid, groups, code):
            prefix = f"import os; from pathlib import Path; os.setgroups({groups!r}); os.setgid({uid}); os.setuid({uid}); "
            return subprocess.run([sys.executable, "-c", prefix + code], capture_output=True, text=True)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "media"
            Path(temp).chmod(0o755)
            directory = root / "documents/letterheads"
            directory.mkdir(parents=True)
            for path in (root, root / "documents", directory):
                os.chown(path, 1000, 1000)
                path.chmod(0o755)
            staged = directory / ".staging"
            before = actor(10002, [10002, 1000], f"Path({str(staged)!r}).mkdir()")
            self.assertNotEqual(before.returncode, 0)
            self.assertIn("PermissionError", before.stderr)
            storage.prepare_document_media(root)
            source = directory / "source.pdf"
            upload = actor(10002, [10002, 1000], f"p=Path({str(staged)!r}); p.mkdir(); p.chmod(0o2770); f=p/'upload'; f.write_bytes(b'private PDF'); f.chmod(0o660); f.rename({str(source)!r})")
            self.assertEqual(upload.returncode, 0, upload.stderr)
            self.assertEqual(source.stat().st_gid, 1000)
            for uid in (1000, 10002):
                read = actor(uid, [uid, 1000], f"assert Path({str(source)!r}).read_bytes()==b'private PDF'")
                self.assertEqual(read.returncode, 0, read.stderr)
            outsider = actor(10003, [10003], f"Path({str(source)!r}).read_bytes()")
            self.assertNotEqual(outsider.returncode, 0)
            self.assertIn("PermissionError", outsider.stderr)

    def test_existing_volume_repair_preserves_sources_and_secret_permissions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            version = root / "documents/letterheads/business/profile/v1"
            version.mkdir(parents=True)
            source = version / "source.pdf"
            source.write_bytes(b"immutable source bytes")
            secret = root / "zatca/secret.pem"
            secret.parent.mkdir()
            secret.write_bytes(b"secret")
            secret.chmod(0o600)
            original_uid = source.stat().st_uid
            for _ in range(2):
                storage.prepare_document_media(root, os.getegid())
            self.assertEqual(source.read_bytes(), b"immutable source bytes")
            self.assertEqual(source.stat().st_uid, original_uid)
            self.assertEqual(stat.S_IMODE(source.stat().st_mode), 0o660)
            self.assertEqual(stat.S_IMODE(version.stat().st_mode), 0o2770)
            self.assertEqual(stat.S_IMODE((root / "documents/letterheads").stat().st_mode), 0o2770)
            self.assertEqual(stat.S_IMODE(secret.stat().st_mode), 0o600)

    def test_symlinked_letterhead_tree_is_rejected_without_changing_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "media"
            outside = Path(temp) / "outside"
            outside.mkdir()
            before = outside.stat().st_mode
            (root / "documents").mkdir(parents=True)
            (root / "documents/letterheads").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                storage.prepare_document_media(root, os.getegid())
            self.assertEqual(outside.stat().st_mode, before)


if __name__ == "__main__":
    unittest.main()
