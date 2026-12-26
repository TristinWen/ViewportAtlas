from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from types import SimpleNamespace
from unittest.mock import MagicMock
import stat

from atlas_guard import _scan, protect, protected_output
from atlas_transaction import exclusive


class GuardAudit(TestCase):
    def test_only_locked_scope_can_reuse_tree_scan(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            out=root/"out"
            folder=out/"frame"
            folder.mkdir(parents=True)
            with patch("atlas_guard._scan", wraps=_scan) as scan:
                with protected_output(root,out,exclusive):
                    protect(root,out,tree=True)
                    protect(root,out,tree=True)
                    self.assertEqual(scan.call_count,1)
                    protect(root,folder,tree=True)
                    self.assertEqual(scan.call_count,2)
                protect(root,out,tree=True)
                self.assertEqual(scan.call_count,3)
            with self.assertRaisesRegex(ValueError,"dedicated"):
                with protected_output(root,root,exclusive):
                    self.fail()
            self.assertFalse((root/".atlas.lock").exists())

    def test_hardlinks_rejected_between_requests_and_on_direct_access(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            out=root/"out"
            file=root/"original"
            file.write_text("private")
            with protected_output(root,out,exclusive):
                folder=out/"case"/"120x160"
                folder.mkdir(parents=True)
                alias=folder/"stale.png"
                try:
                    os.link(file,alias)
                except OSError:
                    self.skipTest("Hard links unavailable")
                with self.assertRaisesRegex(ValueError,"Linked output"):
                    protect(root,alias)
            with self.assertRaisesRegex(ValueError,"Linked artifact"):
                with protected_output(root,out,exclusive):
                    self.fail()

    def test_directory_symlink_is_not_followed(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            out=root/"out"
            out.mkdir()
            try:
                (out/"frame").symlink_to(root,target_is_directory=True)
            except OSError:
                self.skipTest("Symlinks unavailable")
            with self.assertRaises(ValueError):
                protect(root,out,tree=True)

    def test_reparse_and_multiple_link_metadata_fail_closed(self):
        for mode,count,attributes in ((stat.S_IFDIR,1,0x400),(stat.S_IFLNK,1,0),(stat.S_IFREG,2,0)):
            metadata=SimpleNamespace(st_mode=mode,st_nlink=count,st_file_attributes=attributes)
            child=MagicMock()
            child.is_dir.return_value=mode==stat.S_IFDIR
            child.stat.return_value=metadata
            listing=MagicMock()
            listing.__enter__.return_value=[child]
            with (patch("atlas_guard.os.scandir",return_value=listing),
                  patch("atlas_guard.os.lstat",return_value=metadata),
                  self.assertRaisesRegex(ValueError,"Linked artifact")):
                _scan("output")
