"""Edit Mode only. Run explicitly after reviewing the generated host manifest."""
import argparse,math
from datetime import datetime
import json
from pathlib import Path
import re
import tempfile
from duo import HERE, SIZES, load, save, call, image_gate

from settings import ACTIVE,NAMES,selection,options
LAYOUT={'full':'全屏','partial':'非全屏','unknown':'待确认'}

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

def measure(samples,options,rules):
    mode=options.get('layout','unknown')
    body=options.get('body')
    flags=[]
    ratios=[]
    baseline={}
    for index,((width,height),sample) in enumerate(zip(SIZES.values(),samples)):
        label=NAMES[index]
        if not sample.get('verified') and (sample['graphics']<2 or sample['leak']>.998):
            raise ValueError(label+' 可见内容不足')
        if mode=='full' and sample['leak']>rules['leakFraction']:
            flags.append(f"{label} 全屏漏底 {sample['leak']:.1%}")
        controls={}
        found=False
        for path,x,y,a,b,check,masked,button in sample['boxes']:
            if path in options.get('ignore',[]) or (masked and path!=body): continue
            if path==body:
                if a<=x or b<=y: raise ValueError('主体尺寸无效')
                ratios.append((a-x)/(b-y))
                found=True
            if not check and path!=body: continue
            exceeds=max(-x,-y,a-width,b-height)
            if exceeds>rules['overflowPixels']:
                flags.append(f'{label} {path} 越界 {exceeds:.0f}px')
            if button and a>x and b>y and 'mask' not in path.lower():
                controls[path]=(x,y,a,b)
        if body and not found: raise ValueError('找不到可见主体 '+body)
        for path,(x,y,a,b) in controls.items():
            for other,(u,v,c,d) in controls.items():
                if path>=other or path.startswith(other+'/') or other.startswith(path+'/'): continue
                overlap=max(0,min(a,c)-max(x,u))*max(0,min(b,d)-max(y,v))
                share=overlap/min((a-x)*(b-y),(c-u)*(d-v))
                if index==0: baseline[path,other]=share
                elif share>.25 and baseline.get((path,other),1)<.05:
                    flags.append(label+' 新增按钮重叠 '+path+' / '+other)
    if mode=='partial' and ratios:
        for i,ratio in enumerate(ratios[1:],1):
            if abs(ratio/ratios[0]-1)>rules['ratioTolerance']:
                flags.append(f'{NAMES[i]} 主体宽高比变化 {ratio/ratios[0]-1:+.1%}')
    return flags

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
    code=(HERE/'edit.cs.txt').read_text(encoding='utf8')
    code=code.replace('//MESH',(HERE/'mesh.cs.txt').read_text(encoding='utf8')).replace('//SAMPLES',(HERE/'samples.cs.txt').read_text(encoding='utf8'))
    code=code.replace('__RESOLUTIONS__',','.join(f'new Vector2Int({w},{h})' for w,h in SIZES.values()))
    code=code.replace('__MODES__',','.join(map(str,ACTIVE['variants'])))
    code=code.replace('__RW__',str(ACTIVE['ref'][0])).replace('__RH__',str(ACTIVE['ref'][1]))
    code=code.replace('__PARTS__','new string[] {'+', '.join(map(json.dumps,parts))+'}')
    return re.sub(r'__([A-Z_]+)__',lambda m:json.dumps(values[m[1]]),code)

def render(row,folder,rules):
    if not row['prefab']: raise ValueError('待定位 Window 的 Prefab')
    opts=row['options']
    if opts.get('needs') and not opts.get('activate'): raise ValueError(opts['needs'])
    if row['children'] and not opts.get('mounts') and not opts.get('embedded'):
        raise ValueError('待确认子项挂点或内置内容')
    folder.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        file=Path(tmp)/'preview.cs'
        file.write_text(source(row,folder),encoding='utf8')
        call(row['project'],'execute-dynamic-code','--code-file',file)
    samples=[]
    for i,key in enumerate(SIZES):
        sample=load(folder/f'{i}.json')
        try:
            image_gate(folder/f'{i}.png',key)
        except RuntimeError as exc:
            if not opts.get('texts') or not sample.get('verified') or '空图' not in str(exc): raise
        samples.append(sample)
    infer_layout(samples,opts)
    flags=measure(samples,opts,rules)
    mode=opts.get('layout','unknown')
    layout=LAYOUT[mode]
    if mode=='partial' and not opts.get('body'): layout='待确认'
    project=row['project']
    author=opts.get('author',row['author'])
    path=row['prefab']
    note=' · '.join(flags) or '待人工复核构图、间距与内容'
    if opts.get('auto'): note+=' · ULoop 模拟内容 · '+'、'.join(row.get('templates',[]))
    if opts.get('inferred'): note+=' · 主体推断 '+opts['body']
    return dict(key=row['key'],script=row.get('source',''),screenshots=[(folder/f'{i}.png').as_posix() for i in range(len(SIZES))],group='Libra' if path.startswith('Packages/com.withme8.libra/') else project,
                title=row['host'],author=author,project=project,layout=layout,path=path,
                kind=layout,meta=f'Author {author} · {project}',issue=bool(flags),note=note,
                modelNote='ULoop 离屏模型样例' if opts.get('model',row.get('model')) else '',
                imgs=[f'{folder.name}/{i}.png' for i in range(len(SIZES))])

FINAL=HERE/'Duo-界面适配清单.html'

def publish(rows,missing,simulation_page,target=FINAL):
    import base64,html,hashlib
    template=(HERE/'edit.html.in').read_text(encoding='utf8')
    template=template.replace('__PROFILE__',html.escape(ACTIVE['profile'])).replace('__COLS__',str(min(3,len(SIZES))))
    counts=f'有效截图 {len(rows)} 组，待补 {len(missing)} 组。'
    for m in missing:
        counts+='\n'+m['project']+' / '+m['host']+' · '+m['reason']
    template=template.replace('__SELECTION__',selection())
    before,after=template.split('__ROWS__')
    before=before.replace('__SIMULATION__',html.escape(simulation_page,quote=True))
    after=after.replace('__COVERAGE__',json.dumps(counts).replace('<',r'\u003c'))
    temp=target.with_suffix('.building')
    try:
        with temp.open('w',encoding='utf8') as stream:
            stream.write(before)
            stream.write('</script>\n')
            metadata=[];assets={}
            for idx,row in enumerate(rows):
                item=row.copy()
                paths=item.pop('screenshots')
                if len(paths)!=len(SIZES):raise ValueError('截图数量不匹配 '+row['title'])
                item['imgs']=[]
                for i,f in enumerate(paths):
                    payload=Path(f).read_bytes()
                    digest=hashlib.sha256(payload).digest()
                    if digest in assets:
                        item['imgs'].append(assets[digest])
                        continue
                    key=f'png-{idx}-{i}'
                    assets[digest]=key
                    item['imgs'].append(key)
                    stream.write(f'<script type="application/octet-stream" id="{key}">')
                    stream.write(base64.b64encode(payload).decode('ascii'))
                    stream.write('</script>\n')
                metadata.append(item)
            stream.write('<script>\n')
            for item in metadata:
                stream.write('rows.push('+json.dumps(item,ensure_ascii=False).replace('<',r'\u003c')+');\n')
            stream.write(after)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)

def update_report(rows,missing,simulation_page=None):
    from simulation import build
    if simulation_page is None:simulation_page=build(load(HERE/'edit_manifest.json'))
    state=HERE/('report_state_'+ACTIVE['signature']+'.json')
    old=load(state) if state.exists() else dict(rows=[],missing=[])
    merged={r['key']:r for r in old['rows']}
    merged.update({r['key']:r for r in rows})
    pending={(m['project'],m['host']):m for m in old['missing']}
    for r in rows:pending.pop((r['project'],r['title']),None)
    pending.update({(m['project'],m['host']):m for m in missing})
    for key,r in list(merged.items()):
        if (r['project'],r['title']) in pending:del merged[key]
    data=dict(rows=list(merged.values()),missing=list(pending.values()))
    publish(data['rows'],data['missing'],simulation_page)
    save(state,data)

def checkpoint(out,rows,missing):
    save(out/'pending.json',missing)
    save(out/'results.json',rows)

def selected_keys(path,manifest):
    if not path:return None
    doc=load(Path(path))
    if doc.get('schema')!='duo-selection-v1' or not doc.get('items'):raise ValueError('请选择非空 Duo JSON 任务包')
    keys={x['key'] for x in doc['items']}
    known={r['project']+'/'+(r['host'] if r['role']=='window' else r['prefab']) for r in manifest if r['role'] in ('window','prefab')}
    if keys-known:raise ValueError('清单已变化，请重新导出 '+str(keys-known))
    return keys

def wait_editor(project, timeout=60):
    import time
    deadline=time.monotonic()+timeout
    while True:
        try:
            status=call(project,'status')
        except RuntimeError as exc:
            try:status=json.loads(str(exc))
            except ValueError:raise exc
        if status.get('IsPlaying') or status.get('UnityProcessRunning') is False:
            return '需打开对应 Unity 项目并保持编辑模式'
        if status.get('Ready') and status.get('IsPlaying') is False:return ''
        if time.monotonic()>=deadline:
            return str(status.get('Message') or status.get('State') or '编辑器尚未就绪')[:200]
        time.sleep(3)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--quick',action='store_true',help='Only local screenshots and contact sheets')
    modes.add_argument('--report',action='store_true',help='Merge results into the full HTML')
    parser.add_argument('--keep',type=int,default=3,help='Recent completed quick runs to keep')
    parser.add_argument('--items',type=int,choices=range(1,11),help='Sample list length')
    parser.add_argument('--project')
    parser.add_argument('--host')
    parser.add_argument('--selection')
    parser.add_argument('--simulation-only',action='store_true')
    parser.add_argument('--plan-only',action='store_true',help='No Unity calls or screenshots')
    args=options(parser)
    if args.keep<1:parser.error('--keep must be positive')
    quick=args.quick or (not args.report and bool(args.host or args.selection))
    if quick:
        from quick import stitch,finish
        if (HERE/'quick-runs').is_symlink() or (HERE/'quick-runs').exists() and (HERE/'quick-runs').resolve()!=HERE/'quick-runs':
            parser.error('quick-runs must be a local directory')
    rules=load(HERE/'edit_rules.json')
    manifest=load(HERE/'edit_manifest.json')
    wanted=selected_keys(args.selection,manifest)
    from recipes import compile_plans
    plans={p['key']:p for p in compile_plans(manifest, persist=not quick)}
    if args.host:
        matched={r['project']+'/'+(r['host'] if r['role']=='window' else r['prefab']) for r in manifest
                 if r['host']==args.host and r['role'] in ('window','prefab') and (not args.project or args.project==r['project'])}
        wanted=matched if wanted is None else wanted & matched
        if not wanted:parser.error('未找到指定的宿主')
    if args.simulation_only and wanted is None:wanted=set(plans)
    if wanted is not None:
        wanted={plans.get(k,{}).get('redirect',k) for k in wanted}
    if args.plan_only:
        from collections import Counter
        checks=Counter()
        for row in manifest:
            if row['role'] not in ('window','prefab'):continue
            if args.project and args.project!=row['project']:continue
            key=row['project']+'/'+(row['host'] if row['role']=='window' else row['prefab'])
            if wanted is not None and key not in wanted:continue
            plan=plans.get(key,{})
            checks[row['project'],plan.get('status','普通预览')]+=1
        print(checks)
        return
    out=HERE/('quick-runs' if quick else 'previews')/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    out.mkdir(parents=True)
    rows,missing=[],[]
    for project in rules['projects']:
        if args.project and project!=args.project: continue
        if wanted and not any(k.startswith(project+'/') for k in wanted):continue
        try:
            error=wait_editor(project)
        except Exception as e:
            error=str(e)[:200]
        for i,row in enumerate(manifest):
            if row['project']!=project or row['role'] not in ('window','prefab'): continue
            key=project+'/'+(row['host'] if row['role']=='window' else row['prefab'])
            if wanted is not None and key not in wanted:continue
            row=dict(row,key=key)
            plan=plans.get(key,{})
            if plan.get('skip'):
                if wanted:missing.append(dict(project=project,host=row['host'],reason=plan['skip']))
                continue
            row={**row,**plan}
            try:
                if plan.get('block'):raise ValueError(plan['block'])
                if error: raise ValueError(error)
                if args.items is not None:
                    row['options']['itemCount']=args.items
                result=render(row,out/str(i),rules)
                if quick:stitch(result)
                rows.append(result)
            except Exception as exc:
                missing.append(dict(project=project,host=row['host'],path=row['prefab'],reason=str(exc)[:450],simulation=row.get('simulation',[]),author=row['author']))
            if (len(rows)+len(missing))%10==0:checkpoint(out,rows,missing)
        checkpoint(out,rows,missing)
    if quick:
        finish(out,rows,args.keep)
        if not rows:raise SystemExit(f'No valid screenshots. Check {out}/pending.json')
    else:
        update_report(rows,missing)
    print(out if quick else FINAL,len(rows),'groups',len(missing),'pending')

if __name__=='__main__':
    main()
