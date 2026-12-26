import tempfile
import unittest
from pathlib import Path

from offline_ui import Preview
from test_compositing import CHILD, MASK, PARENT


class StaticBranch(unittest.TestCase):
    def scene(self, source):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        file = root / "Assets/Host.prefab"
        file.parent.mkdir()
        file.write_text(source)
        return Preview(root, file)

    def test_replay_different_background_and_disabled_cache_match(self):
        scene = self.scene(
            PARENT
            + CHILD.replace("x: 10, y: 20", "x: 6, y: 8").replace("a: 1}", "a: 0.5}")
        )
        base = scene.draw(100, 80)
        hit = scene.draw(100, 80, background=(0, 10, 250, 255))
        self.assertEqual(scene.index.render_cache_stats()["branch"]["hits"], 1)
        self.assertEqual(base[2], hit[2])
        scene.index.branches.enabled = False
        fresh = scene.draw(100, 80, background=(0, 10, 250, 255))
        self.assertEqual(hit[0].tobytes(), fresh[0].tobytes())
        self.assertEqual(hit[1:], fresh[1:])
        scene.index.branches.enabled = True
        scene.images[11][0]["m_Color"]["b"] = 1
        changed = scene.draw(100, 80)
        self.assertNotEqual(changed[0].tobytes(), base[0].tobytes())

    def test_bypass_mask_rotation_and_transparent_parent(self):
        for source in [
            PARENT + MASK + CHILD,
            PARENT
            + CHILD.replace(
                "  m_Pivot:", "  m_LocalRotation: {x: 0, y: 0, z: 1, w: 0}\n  m_Pivot:"
            ),
            PARENT.replace("a: 1}", "a: 0.5}") + CHILD,
        ]:
            scene = self.scene(source)
            scene.draw(100, 80)
            scene.draw(100, 80)
            self.assertEqual(scene.index.branches.hits, 0)
