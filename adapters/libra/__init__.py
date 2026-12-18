"""Libra-specific discovery, model fixtures and layout policies."""
import json,re,math
from settings import SIZES
from pathlib import Path
from duo import HERE,load
from adapters import assemble
from .projects import PROJECTS
from .scan import scan
from .recipes import compile_plans
from .simulation import build
DIR=Path(__file__).parent

rescan=False

def rules():
    return load(HERE/'edit_rules.json')

def group(row):
    return 'Libra' if row['prefab'].startswith('Packages/com.withme8.libra/') else row['project']

def infer_layout(samples,opts):
    if opts.get('layout')!='auto':return
    opts['layout']='unknown'
    # Infer a stable foreground panel, never infer fullscreen from opacity alone.
    choices=[]
    for path,x,y,a,b,check,masked,button in samples[0]['boxes']:
        if masked or button or path.count('/')>1:continue
        leaf=path.split('/')[-1].lower()
        if leaf=='node_panels':continue
        if not re.search(r'panel|dialog|popup|window|node_content|img_ui_tips_bg',leaf):continue
        area=(a-x)*(b-y)/(math.prod(next(iter(SIZES.values()))))
        if not .05<area<.91:continue
        if all(sum(t[0]==path and not t[6] and t[3]>t[1] and t[4]>t[2] for t in s['boxes'])==1 for s in samples):
            choices.append((area,path))
    if len(choices)==1:
        opts.update(layout='partial',body=choices[0][1],inferred=True)

def source(row,folder):
    opts=row['options']
    model=opts.get('model',row.get('model')) or {}
    parts=model.get('parts',[])
    path=model.get('path','')
    if model.get('kind')=='avatar' and not path:
        root='Packages/com.withme8.libra/Res/libra_player/Female'
        path=root+'/Female_Skeleton.prefab'
        parts=parts or [f'{root}/Female_{p}/LOD0/Female_{p}_LOD0.prefab' for p in ('Cloth','Head','Hair')]
    if model and not path: raise ValueError('待指定本地模型资源和槽位')
    fixture={k:opts.get(k,v) for k,v in dict(itemCount=3,framePhoto=False,texts={},images={},hidden=[],activate=[],particleTime=0,auto=False,listSample=False,icon="",photo="",title="",fade=False,display="",rawTarget="",videoTarget="").items()}
    if type(fixture['itemCount']) is not int or not 1<=fixture['itemCount']<=10:raise ValueError('Invalid sample list size')
    values=dict(DIFFUSE=model.get('texture',''),FIXTURE=json.dumps(fixture,ensure_ascii=False),WINDOW=row['prefab'],MODEL=path,OUT=folder.as_posix(),SLOT=model.get('slot',''),
                BODY=opts.get('body',''),MOUNTS=json.dumps(opts.get('mounts',[]),ensure_ascii=False),
                FILL=opts.get('fillRoot',row['role']=='window'),YAW=str(model.get('yaw',180)),
                ELEVATION=str(model.get('elevation',0)),CAMERA_YAW=str(model.get('cameraYaw',0)))
    code=assemble('libra')
    code=code.replace('//MESH',(DIR/'mesh.cs.txt').read_text(encoding='utf8')).replace('//SAMPLES',(DIR/'samples.cs.txt').read_text(encoding='utf8'))
    code=code.replace('__PARTS__','new string[] {'+', '.join(map(json.dumps,parts))+'}')
    return re.sub(r'__([A-Z_]+)__',lambda m:json.dumps(values[m[1]]) if m[1] in values else m[0],code)
