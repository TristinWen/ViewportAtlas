"""Independent public regression pairs, replayed cold, warm, and forced."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os

from atlas_checks import digest, read, review
from project_rules import save


class RegressionPairs(TestCase):
    def fixtures(self):
        title=dict(path="card/title",fileID=2,graphic="text",rect=[20,0,80,20],
                   inkRect=[20,0,30,20],drawOrder=0,stableId="title")
        overlay=dict(path="veil",fileID=3,graphic="image",drawOrder=1,
                     rect=[0,0,100,20],alphaGrid=([255]*4+[0]*4)*8,alphaRect=[20,0,40,20])
        yield "paint", [title,overlay],[title,dict(overlay,alphaGrid=[0]*64)],"text-obscured"
        title=dict(title,tmp=dict(requestedFontSize=24,fontSize=18,widthScale=.9))
        yield "type", [dict(title,tmp=dict(requestedFontSize=24,fontSize=12))],[title],"small-text"
        yield "glyph",[dict(title,tmp=dict(missingGlyphs=1,fontRuns=[dict(missing=True,start=0)]))],[title],"missing-glyph"
        child=dict(path="panel/control",fileID=4,graphic="image",rect=[-10,10,25,20],
                   interactive=True,scrollAxes=[False,True])
        parent=dict(path="panel",fileID=1,rect=[-10,0,80,60])
        corrected=[dict(parent,rect=[0,0,80,60]),dict(child,rect=[0,10,25,20])]
        yield "ancestor",[parent,child],corrected,"bounds"
        yield "scroll",[child],[dict(child,scrollAxes=[True,False])],"bounds"
        yield "waiver",[child],corrected[1:],"bounds"

    def test_cold_warm_force_review_equivalence(self):
        with TemporaryDirectory() as d, patch.dict(os.environ,VIEWPORTATLAS_HOME=d):
            output=Path(d).resolve()/"review"
            options=dict(localeFonts={"zh":dict(minFont=16)}, exemptions=[
                dict(kind="bounds",path="panel/control",case="waiver",reason="expires",expires="2000-01-01")])
            rows=[]
            for name,bad,good,rule in self.fixtures():
                for suffix,nodes in (("",bad),("_clean",good)):
                    row=dict(case=name+suffix,width=120,height=120,geometryOnly=True,locale="zh-Hans")
                    rows.append(row)
                    folder=output/row["case"]/"120x120"
                    save(folder/"offline.json",dict(nodes=nodes,warnings=[]))
                    save(folder/"offline.stamp",dict(outputs=[digest(folder/"offline.json")]))
            save(output/"suite.json",rows)
            artifacts=["issues.json","groups.json","coverage.json","exemption-audit.json","index.html"]
            def snapshot():
                return {p:digest(output/p) for p in artifacts}
            cold=review(output,options,True)
            self.assertEqual(cold["checked"],len(rows))
            self.assertEqual(cold["expiredExemptions"],1)
            cases={item["case"]:item for item in read(output/"issues.json")}
            self.assertEqual(len(cases),len(rows)//2)
            for name,_,_,rule in self.fixtures():
                self.assertEqual(cases[name]["kind"],rule)
                self.assertNotIn(name+"_clean",cases)
            self.assertEqual(cases["ancestor"]["firstAffectedAncestor"],"panel")
            expected=snapshot()
            for force in (False,True):
                stats=review(output,options,True,force)
                self.assertEqual(stats["checked"],len(rows) if force else 0)
                self.assertEqual((stats["changed"],stats["added"],stats["resolved"]),(0,0,0))
                self.assertEqual(snapshot(),expected)
