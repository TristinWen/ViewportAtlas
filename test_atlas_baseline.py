from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from PIL import Image

from atlas_checks import review, save, digest, read
from atlas_baseline import manage


class Baseline(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def verify(
        self,
        cases="A",
        options=None,
        mode="auto",
        geometry=False,
        project="p",
        nodes=None,
        color="white",
        environment=None,
    ):
        if nodes is None:
            nodes = [dict(path="a", fileID=1, rect=[-8, 0, 16, 16], graphic="image")]
        rows = []
        for case in cases:
            folder = self.root / case / "50x50"
            folder.mkdir(parents=True, exist_ok=True)
            save(folder / "offline.json", dict(nodes=nodes, warnings=[]))
            outputs = [digest(folder / "offline.json")]
            if not geometry:
                Image.new("RGB", (50, 50), color).save(folder / "offline.png")
                outputs.insert(0, digest(folder / "offline.png"))
            save(folder / "offline.stamp", dict(outputs=outputs))
            rows.append(
                dict(
                    case=case,
                    width=50,
                    height=50,
                    projectId=project,
                    conditions=environment,
                    geometryOnly=geometry,
                )
            )
        save(self.root / "suite.json", rows)
        return review(self.root, options or {}, True, mode=mode)

    def test_partial_recheck_keeps_untested(self):
        self.verify("AB")
        self.assertEqual(self.verify()["untested"], 1)
        self.assertEqual(self.verify("AB")["added"], 0)
        self.assertEqual(self.verify(project="q")["newScopes"], 1)
        self.assertEqual(manage(self.root, "status")["approved"], 3)
        self.assertEqual(self.verify(geometry=True)["newScopes"], 1)
        self.assertEqual(
            read(self.root / "coverage.json")["cases"][0]["pixels"], "pending"
        )

    def test_freeze_and_change_reasons(self):
        self.verify()
        self.assertEqual(manage(self.root, "freeze")["pinned"], 1)
        base = dict(path="a", fileID=1, rect=[0, 0, 16, 16], graphic="image")
        self.assertEqual(self.verify(nodes=[])["deleted"], 1)
        self.assertEqual(self.verify(nodes=[dict(base, hidden=True)])["hidden"], 1)
        self.assertEqual(self.verify(options={"ignore": ["a"]})["ignored"], 1)
        self.assertEqual(self.verify(environment={"font": "other"})["rebaseline"], 1)
        self.assertEqual(self.verify(nodes=[base])["resolved"], 1)
        manage(self.root, "accept")
        manage(self.root, "unfreeze")
        self.assertFalse(list((self.root / "approved").glob("*.png")))
        self.assertEqual(self.verify(mode="compare")["added"], 1)
        self.assertEqual(self.verify()["added"], 1)
        self.assertEqual(manage(self.root, "reset")["approved"], 0)

    def test_keyed_repeat_and_non_rule_changes(self):
        nodes = [
            dict(
                path="List/row",
                fileID="X",
                itemKey=n,
                rect=[-8, n * 16, 16, 16],
                graphic="text",
                textHash=str(n),
            )
            for n in range(2)
        ]
        self.assertEqual(self.verify(nodes=nodes)["groups"], 2)
        nodes[0].update(textHash="abc", path="List/row-new")
        result = self.verify(nodes=nodes[::-1], color="black")
        self.assertEqual(
            (result["added"], result["observations"], result["appearance"]), (0, 1, 1)
        )

    def test_diagram_and_dimensions(self):
        from atlas_quality import confidence, warning

        node = dict(path="root/item", fileID=1, rect=[-22, 5, 13, 12], graphic="image")
        self.verify(nodes=[node])
        group = read(self.root / "groups.json")[0]
        self.assertEqual((group["evidenceType"], group["edgeDistance"]), ("diagram", 9))
        self.assertTrue((self.root / group["example"]).exists())
        warnings = [warning("任意本地化文案", "font-fallback", "root/item")]
        quality = confidence([node], warnings)
        self.assertFalse(quality["needsReview"])
        self.assertTrue(quality["dimensions"]["geometry"]["comparable"])
        self.assertFalse(quality["dimensions"]["appearance"]["comparable"])
        warnings.append(warning("任意本地化文案", "texture-unresolved", "root/item"))
        self.assertTrue(confidence([node], warnings)["blocking"])
        self.assertFalse(confidence([dict(node, hidden=True)], warnings)["needsReview"])

    def test_labels_package_and_holdout(self):
        from atlas_feedback import run
        from zipfile import ZipFile

        self.verify()
        group = read(self.root / "groups.json")[0]["groupId"]
        result = run(
            self.root,
            "label",
            group=group,
            verdict="confirmed",
            reason="private-reason",
        )
        holdout = result["project"]
        self.assertIsNone(
            run(self.root, "score", holdout=holdout)["rules"]["bounds"]["recall"]
        )
        run(
            self.root,
            "label",
            case="A",
            size="50x50",
            node="a",
            kind="offscreen",
            verdict="expected",
            reason="non-issue",
        )
        summary = run(self.root, "score", holdout=holdout)["rules"]
        self.assertEqual((summary["bounds"]["tp"], summary["offscreen"]["tn"]), (1, 1))
        self.assertNotIn(
            "private-reason", Path(run(self.root, "export")["path"]).read_text()
        )
        with ZipFile(run(self.root, "package")["path"]) as archive:
            self.assertEqual(archive.namelist(), ["review.json"])
            self.assertNotIn(b'"path"', archive.read("review.json"))
        self.verify(geometry=True)
        page = (self.root / "index.html").read_text(encoding="utf8")
        self.assertIn("pixels pending", page)
        self.assertNotIn("offline.png", page)

    def test_warm_report_preserves_artifact_inodes(self):
        self.verify()
        files = [
            "index.html",
            "issues.json",
            "groups.json",
            "verified.json",
            "A/50x50/checks.json",
            "A/50x50/issue-0.png",
        ]

        def stamps():
            return [
                (f.stat().st_ino, f.stat().st_mtime_ns)
                for f in (self.root / name for name in files)
            ]

        before = stamps()
        self.assertEqual(self.verify()["checked"], 0)
        self.assertEqual(before, stamps())

    def test_fixture_preview_redaction_and_replay(self):
        from atlas_feedback import run

        label = dict(
            path="private/team/title",
            fileID="private-file",
            rect=[-15, 5, 40, 16],
            graphic="text",
            text="private name",
            textLength=12,
            textLines=[12],
        )
        self.verify(nodes=[label])
        group = read(self.root / "groups.json")[0]["groupId"]
        preview = run(self.root, "fixture", group=group)
        self.assertTrue(Path(preview["preview"]).exists())
        self.assertIsNone(preview["path"])
        for mode in ("geometry", "lengths"):
            output = self.root / (mode + ".json")
            result = run(
                self.root, "fixture", group=group, redaction=mode, destination=output
            )
            self.assertTrue(result["reproduced"])
            self.assertNotIn("private", output.read_text())
            self.assertEqual("textLines" in output.read_text(), mode == "lengths")
            self.assertTrue(run(self.root, "replay", destination=output)["reproduced"])
            fixture = read(output)
            fixture["frames"][0]["nodes"][0]["rect"][0] = 0
            save(output, fixture)
            self.assertFalse(run(self.root, "replay", destination=output)["reproduced"])

    def test_expected_nodes_and_required_dimensions(self):
        options = dict(
            expectedNodes=["required", dict(path="optional", case="B")],
            requiredDimensions=["appearance"],
            requireRelations=True,
        )
        stats = self.verify(geometry=True, options=options)
        self.assertEqual(stats["unknown"], 1)
        report = read(self.root / "coverage.json")
        self.assertEqual(
            report["planned"],
            sum(
                report[k]
                for k in ("rendered", "reused", "skipped", "unknown", "failed")
            ),
        )
        self.assertEqual(
            set(report["cases"][0]["reasons"]),
            {
                "required-node-unavailable",
                "insufficient-relation-samples",
                "incomparable-appearance",
            },
        )
        self.assertEqual(manage(self.root, "status")["approved"], 0)
        with self.assertRaisesRegex(ValueError, "missing verification"):
            manage(self.root, "accept")

    def test_missing_peer_in_one_size_is_not_a_repair(self):
        rows = []
        for width in (200, 210, 220):
            rows.append(
                dict(case="controls", width=width, height=400, geometryOnly=True)
            )
        save(self.root / "suite.json", rows)

        def draw(missing):
            for row in rows:
                width = row["width"]
                folder = self.root / "controls" / f"{width}x400"
                nodes = [
                    dict(
                        path="a",
                        fileID="a",
                        rect=[15, 30, 20, 20],
                        graphic="image",
                        interactive=True,
                    )
                ]
                if not missing or width != 200:
                    nodes.append(
                        dict(
                            path="b",
                            fileID="b",
                            rect=[55, 60 if width == 220 else 30, 20, 20],
                            graphic="image",
                            interactive=True,
                        )
                    )
                save(folder / "offline.json", dict(nodes=nodes, warnings=[]))
                save(
                    folder / "offline.stamp",
                    dict(outputs=[digest(folder / "offline.json")]),
                )
            return review(self.root, {}, True)

        self.assertGreater(draw(False)["issues"], 0)
        result = draw(True)
        self.assertGreater(result["unverified"], 0)
        self.assertEqual(result["resolved"], 0)
