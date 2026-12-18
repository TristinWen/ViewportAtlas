import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adapters import ugui, adapter_for
from duo import load
from edit_preview import source, update_report
from settings import ACTIVE

RECT = """--- !u!224 &123
RectTransform:
  m_GameObject: {fileID: 1}
  m_Father: {fileID: 0}
"""

def instance(parent):
    return f"""--- !u!1001 &4
PrefabInstance:
  m_TransformParent: {{fileID: {parent}}}
  m_SourcePrefab: {{fileID: 100100000, guid: abc}}
"""


class AdapterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folder = self.root/'Assets'
        folder.mkdir()
        (folder/'Q7.prefab').write_text(RECT)
        (folder/'Q7.prefab.meta').write_text('guid: abc')
        (folder/'Panel.prefab').write_text(RECT + instance(123))
        (folder/'FooItem.prefab').write_text(instance(0))
        (folder/'Window.prefab').write_text('--- !u!4 &9\nTransform:')
        (folder/'Dummy.Unity').mkdir()

    def scan(self, **config):
        return {r['host']:r for r in ugui.scan(ugui.rules(self.root,config))}

    def test_structure(self):
        rows = self.scan()
        self.assertEqual({k:v['role'] for k,v in rows.items()},
                         {'Panel':'prefab','FooItem':'prefab','Q7':'child'})
        self.assertEqual(rows['Panel']['children'], ['Assets/Q7.prefab'])
        (self.root/'Assets/Main.unity').write_text(instance(42))
        self.assertEqual(self.scan()['Q7']['role'],'prefab')
        self.assertEqual(self.scan(overrides={'Assets/Q7.prefab':{'role':'support'}})['Q7']['role'],'support')

    def test_source_and_queue(self):
        rows = self.scan(overrides={'Assets/Panel.prefab':dict(
            texts={'Card/Title':'A"B'},reference=[800,1200],match=.5,author='A&B')})
        code = source(rows['Panel'],self.root)
        for token in ('Libra','Newtonsoft','TMPro','__WIDTH__','__SETUP__','modelScene'):
            self.assertNotIn(token,code)
        self.assertIn('800.0f',code)
        self.assertIn('A&amp;B',ugui.build(list(rows.values())))
        self.assertEqual(adapter_for({}).__name__,'adapters.libra')

    def test_same_name_pending(self):
        ok = dict(project='P',title='Menu',key='P/A',path='A')
        missing = dict(project='P',host='Menu',path='B')
        with patch('edit_preview.publish'):
            update_report([ok],[missing],'',self.root)
        data = load(self.root/('report_state_'+ACTIVE['signature']+'.json'))
        self.assertEqual(data,dict(rows=[ok],missing=[missing]))
