"""Synthetic serialization shapes. These fixtures do not certify Unity versions."""

import tempfile
from pathlib import Path
import unittest
from offline_assets import AssetIndex, documents
from test_variant_chain import instance, BASE


class Formats(unittest.TestCase):
    def test_serialization_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "Assets"
            assets.mkdir()
            (assets / "Base.prefab").write_text(BASE)
            (assets / "Base.prefab.meta").write_text("guid: " + "a" * 32)
            host = assets / "Variant.prefab"
            index = AssetIndex(tmp)
            for version in (1, 2, 3):
                text = instance(11, "a", [("m_Count", 9)]).replace(
                    "serializedVersion: 3", "serializedVersion: " + str(version)
                )
                host.write_bytes(("\ufeff" + text.replace("\n", "\r\n")).encode("utf8"))
                self.assertEqual(documents(host, index, [])["11/33"][1]["m_Count"], 9)
            for body, reason in [
                ("PrefabInstance: {}", "malformed"),
                ("Prefab: {m_ParentPrefab: {fileID: 2}}", "legacy"),
                ("GameObject: {self: &ref [*ref]}", "malformed"),
            ]:
                host.write_text("--- !u!1 &1\n" + body)
                with self.assertRaisesRegex(ValueError, reason):
                    documents(host, index, [])
            host.write_text("--- !u!1 &1\nGameObject: {m_Name: 'R &D'}")
            self.assertEqual(documents(host, index, [])[1][1]["m_Name"], "R &D")
            with self.assertRaisesRegex(ValueError, "byte budget"):
                documents(host, index, [], budget=[10, 10, 10])
