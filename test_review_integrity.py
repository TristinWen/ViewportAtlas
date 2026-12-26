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
