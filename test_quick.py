"""Offline regression checks for the quick verification path."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from quick import MARKER, prune
from edit_preview import wait_editor


class QuickTests(unittest.TestCase):
    def test_prune_only_known_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, current, unknown = [root/f'20261218-000000-{i:06}' for i in range(3)]
            for folder in (old,current,unknown):
                (folder/'1').mkdir(parents=True)
                (folder/'1/0.png').touch()
            for folder in (old,current):
                (folder/MARKER).write_bytes(b'quick-v1')
            (old/'1/mine.jpg').touch()
            prune(root,1)
            self.assertFalse((old/'1/0.png').exists())
            self.assertTrue((old/'1/mine.jpg').exists())
            self.assertTrue((current/'1/0.png').exists())
            self.assertTrue((unknown/'1/0.png').exists())

    def test_wait_for_reload(self):
        with patch('time.sleep'), patch('unity_capture.call', side_effect=[
            RuntimeError('{"State":"ServerUnavailable","UnityProcessRunning":true}'),
            dict(Ready=True,IsPlaying=False)
        ]):
            self.assertEqual(wait_editor('Hometown'),'')

    def test_reject_play_mode(self):
        with patch('unity_capture.call',return_value=dict(Ready=True,IsPlaying=True)):
            self.assertTrue(wait_editor('ChatRoom'))
