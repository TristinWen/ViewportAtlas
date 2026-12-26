from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
import json

from PIL import Image
from atlas_feedback import run
from project_rules import save


class Sharing(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out=Path(temp.name).resolve()
        self.folder=self.out/"confidential"/"80x40"
        self.folder.mkdir(parents=True)
        save(self.out/"suite.json",[dict(projectId="private-id",case="confidential",
                                        width=80,height=40,runId="one")])
        save(self.folder/"offline.stamp",dict(key="private-version",inputs={}))
        save(self.folder/"offline.json",dict(nodes=[
            dict(path="name</script>",fileID=1,rect=[-5,5,25,20],graphic="text"),
            dict(path="other",fileID=2,rect=[35,5,25,20],graphic="text")]))
        self.group=dict(case="confidential",sizes=["80x40"],path="name</script>",kind="bounds",
                        rect=[-5,5,25,20],priority="medium",groupId="first")
        save(self.out/"groups.json",[self.group])
        save(self.out/"issues.json",[dict(self.group,size="80x40")])
        Image.new("RGB",(80,40),"red").save(self.folder/"offline.png")

    def test_share_masks_original_pixels_and_fails_closed(self):
        mask=self.out/"mask.json"
        save(mask,dict(masks=[dict(node="name*")]))
        result=run(self.out,"package",mask_file=mask,images=True)
        with ZipFile(result["path"]) as archive:
            data=archive.read("review.json")
            for field in (b"private",b"confidential",b"</script>"):
                self.assertNotIn(field,data)
            im=Image.open(BytesIO(archive.read("evidence/0000.png")))
            self.assertEqual(im.getpixel((8,12)),(0,0,0))
            self.assertEqual(im.getpixel((40,12)),(255,0,0))
        save(mask,[dict(node="missing")])
        target=self.out/"fail.zip"
        with self.assertRaises(ValueError):
            run(self.out,"package",mask_file=mask,images=True,destination=target)
        self.assertFalse(target.exists())

    def test_blind_review_with_unflagged_miss_and_no_leaked_decisions(self):
        result=run(self.out,"blind")
        self.assertEqual(result["count"],2)
        with ZipFile(result["path"]) as archive:
            text=archive.read("review.json")
            self.assertNotIn(b"detected",text)
            self.assertNotIn(b"confidential",text)
            sheet=json.loads(text)
        answered=self.out/"answers.json"
        save(answered,sheet)
        with self.assertRaisesRegex(ValueError,"Identify"):
            run(self.out,"grade",destination=answered)
        for item in sheet["items"]:
            item.update(verdict="confirmed",reason="synthetic review")
        sheet["reviewerType"]="assisted"
        save(answered,sheet)
        grade=run(self.out,"grade",destination=answered,holdout=result["project"])
        self.assertEqual(grade["rules"]["bounds"]["recall"],.5)
        self.assertFalse(grade["independentReviewVerified"])
        with self.assertRaisesRegex(ValueError,"holdout"):
            run(self.out,"grade",destination=answered,holdout="another-project")
