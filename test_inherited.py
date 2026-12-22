import unittest
from offline_assets import remove_inherited, apply_override


class InheritedTests(unittest.TestCase):
    def test_array(self):
        d = dict(a=[dict(b=2)])
        for i, ok in [(0, True), (1, False), (-1, False)]:
            self.assertEqual(
                apply_override(d, dict(propertyPath=f"a.Array.data[{i}].b", value="7")),
                ok,
            )
        self.assertEqual(d["a"][0]["b"], 7)

    def test_remove(self):
        nodes = {}
        for n in [1, 2, 3]:
            nodes[n] = ("GameObject", {})
            nodes[n + 10] = (
                "RectTransform",
                dict(
                    m_GameObject=dict(fileID=n),
                    m_Children=[dict(fileID=n + 11)] if n < 3 else [],
                ),
            )
            nodes[n + 20] = ("MonoBehaviour", dict(m_GameObject=dict(fileID=n)))
        remove_inherited(
            nodes,
            dict(
                m_RemovedGameObjects=[dict(fileID=2)],
                m_RemovedComponents=[dict(fileID=21)],
            ),
            [],
        )
        self.assertEqual(set(nodes), {1, 11})
        self.assertFalse(nodes[11][1]["m_Children"])
