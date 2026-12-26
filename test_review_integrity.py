from unittest import TestCase
from atlas_checks import detect
from atlas_constraints import locale_options


def find(nodes,options=None):
    return detect(dict(nodes=nodes,warnings=[]),300,200,options or {})


class Integrity(TestCase):
    def test_offset_alpha_cells_intersect_ink_instead_of_padding(self):
        label=dict(path="label",fileID=1,rect=[0,0,160,50],inkRect=[50,10,20,20],
                   graphic="text",drawOrder=1)
        layer=dict(path="image",fileID=2,rect=[0,0,160,50],alphaRect=[40,0,100,50],
                   graphic="image",drawOrder=2,alphaGrid=[0]*64)
        self.assertFalse(find([label,layer]))
        layer["alphaGrid"]=([255]*4+[0]*4)*8
        (item,)=find([label,layer])
        self.assertEqual((item["kind"],item["sampledPixels"],item["fraction"]),
                         ("text-obscured",64,1))
        label["inkRect"]=[100,10,20,20]
        self.assertFalse(find([label,layer]))
        layer["drawOrder"]=0
        self.assertFalse(find([label,layer]))

    def test_locale_font_metrics_preserve_zero_cluster(self):
        options=locale_options(dict(localeFonts={"zh":dict(minFont=10,minWidthScale=.9),
                                 "zh-cn":dict(minFontRatio=.8)}),"zh_CN")
        node=dict(path="label",fileID=1,rect=[0,0,160,50],graphic="text",
                  tmp=dict(fontSize=12,requestedFontSize=20,sizeReason="best-fit",widthScale=.7,
                           missingGlyphs=2,fontRuns=[dict(missing=True,start=0)]))
        items=find([node],options)
        self.assertEqual([i["kind"] for i in items],["small-text","compressed-text","missing-glyph"])
        for item in items:
            self.assertEqual((item["minimum"],item["firstMissingCluster"],item["reason"]),(16,0,"best-fit"))

    def test_trace_parent_without_its_own_graphic(self):
        from atlas_constraints import causes
        parent=dict(path="root",fileID=1,rect=[-25,0,100,40],
                    trace=dict(causes=dict(steps=[
                      dict(stage="anchor",rect=[0,160,100,40]),
                      dict(stage="assign",rect=[-25,160,100,40])])))
        nodes=[parent]+[dict(path="root/"+p,fileID=p,rect=[-25,y,50,15],
                            graphic="image",interactive=True) for p,y in (("a",0),("b",18))]
        result=find(nodes)
        causes(result)
        self.assertEqual(result[0]["firstFailure"]["stage"],"assign")
        self.assertEqual(result[0]["affectedDescendants"],2)
        self.assertEqual(result[0]["firstAffectedAncestor"],"root")

    def test_expiration_audit_does_not_suppress_other_states(self):
        from atlas_constraints import Exemptions
        from datetime import date
        rule=dict(case="one",path="root",kind="bounds",reason="bleed",state="intro")
        audit=Exemptions(dict(exemptions=[dict(rule,expires="2026-01-01"),
            dict(rule,expires="2026-01-05")]),date(2026,1,2))
        audit.observe(dict(case="one",state="intro"),"90x80")
        item=dict(case="one",path="root",kind="bounds",size="90x80")
        self.assertIsNone(audit.match(item,dict(state="done")))
        self.assertTrue(audit.match(item,dict(state="intro")))
        self.assertEqual(audit.report()["counts"],{"expired":1,"expiring":1})

    def test_structured_diagnostics_disambiguate_translated_node(self):
        from atlas_quality import warning, diagnostics, confidence
        nodes=[dict(path=p+"/label",fileID=p,stableId=p,graphic="text",
                    rect=[0,0,50,20],visibleRect=[10,0,40,20]) for p in ("a","b")]
        warnings=[warning("已截断","text-overflow","label","TMP",node="b"),
                  warning("translated again","font-fallback","label")]
        records=list(diagnostics(nodes,warnings))
        self.assertEqual(records[0]["path"],"b/label")
        self.assertEqual(records[0]["region"],[10,0,40,20])
        self.assertTrue(records[1]["ambiguous"])
        self.assertIsNone(records[1]["region"])
        self.assertEqual(confidence(nodes,warnings)["warningSources"],{"structured":2})
        found=detect(dict(nodes=nodes,warnings=warnings),200,200,{})
        self.assertEqual([f["path"] for f in found],["b/label"])
