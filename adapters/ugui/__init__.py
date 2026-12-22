"""Unity text serialization discovery, independent of naming conventions."""
import json
import re
from pathlib import Path
from adapters import assemble
from adapters.queue import queue_page

rescan=True

def rules(root,config):
    return dict(root=root,projects=[root.name],overrides=config.get('overrides',{}),
                defaults=config.get('defaults',{}),overflowPixels=2,ratioTolerance=.05,leakFraction=.001)

def assets(root):
    yield root/'Assets','Assets'
    for file in sorted((root/'Packages').glob('*/package.json')):
        name=json.loads(file.read_text(encoding='utf-8-sig'))['name']
        if not name.startswith('com.unity.'):
            yield file.parent,'Packages/'+name

def inspect(text):
    refs=[]
    base=None
    rect=None
    canvases=set()
    tags=set()
    for block in text.split('--- !u!')[1:]:
        kind=block.partition(' ')[0]
        obj=re.search(r'm_GameObject: \{fileID: (-?\d+)',block)
        if kind=='1001':
            target=re.search(r'm_SourcePrefab: .*?guid: (\w+)',block)
            if target:
                if 'm_TransformParent: {fileID: 0}' in block:
                    base=target[1]
                else:
                    refs.append(target[1])
        if kind=='224' and obj and 'm_Father: {fileID: 0}' in block:
            rect=obj[1]
        if kind=='223' and obj:
            canvases.add(obj[1])
        if kind=='114':
            for field,tag in [('m_Viewport:', '滚动区域'),('m_ChildAlignment:', '布局组'),
                              ('m_Texture:', '纹理'),('m_UiScaleMode:', 'CanvasScaler')]:
                if field in block:tags.add(tag)
    return rect is not None,rect in canvases,base,refs,tags

def scan(config):
    root=config['root']
    data={}
    guids={}
    scenes=set()
    for folder,prefix in assets(root):
        for ext in ('*.prefab','*.unity'):
            for file in sorted(folder.rglob(ext)):
                relative=file.relative_to(folder)
                if not file.is_file() or 'Editor' in relative.parts or any(s.endswith('~') for s in relative.parts):continue
                path=prefix+'/'+relative.as_posix()
                text=file.read_text(encoding='utf-8-sig',errors='replace')
                if ext=='*.unity':
                    scenes.update(re.findall(r'm_SourcePrefab: .*?guid: (\w+)',text))
                    continue
                meta=Path(str(file)+'.meta')
                if meta.exists():
                    guid=re.search(r'^guid: (\w+)',meta.read_text(encoding='utf8'),re.M)
                    if guid:guids[guid[1]]=path
                data[path]=inspect(text)
    unknown=set(config['overrides'])-data.keys()
    if unknown:raise ValueError('Unknown prefab overrides: '+str(sorted(unknown)))
    hosts={}
    for path,(ui,canvas,base,refs,tags) in data.items():
        seen={path}
        refs=set(refs)
        while base in guids and guids[base] not in seen:
            seen.add(guids[base])
            parent,has_canvas,base,nested,features=data[guids[base]]
            ui|=parent
            canvas|=has_canvas
            refs.update(nested)
            tags=tags|features
        if ui or path in config['overrides']:
            hosts[path]=(canvas,sorted({guids[g] for g in refs if g in guids}),tags)
    nested={p for _,children,_ in hosts.values() for p in children}
    independent={guids[g] for g in scenes if g in guids}
    rows=[]
    for path,(canvas,children,tags) in hosts.items():
        opts={'embedded':True,'minGraphics':1,'fillRoot':canvas,**config['defaults'],
              **config['overrides'].get(path,{})}
        child=path in nested and path not in independent and not canvas
        role=opts.get('role','child' if child else 'prefab')
        if role not in ('prefab','child','support'):raise ValueError('Invalid role '+path)
        rows.append(dict(adapter='ugui',project=root.name,host=Path(path).stem,
                         prefab=path,role=role,author=opts.get('author','未署名'),
                         children=children,options=opts,templates=sorted(tags)))
    return rows

def group(row):
    return row['project']

def infer_layout(samples,opts):
    # A stretched Canvas alone does not imply an opaque fullscreen UI.
    if opts.get('layout','auto')=='auto':
        opts['layout']='partial' if opts.get('body') else 'unknown'

def compile_plans(rows,persist=True):
    for row in rows:
        if row['role']!='prefab':continue
        opts=row['options']
        if opts.get('activate') or opts.get('texts') or opts.get('needs'):
            yield dict(key=row['project']+'/'+row['prefab'],templates=row['templates'],
                       status=opts.get('needs') or '已配置 · 未实拍',block=opts.get('needs'))

def build(rows):
    records=[]
    plans={p['key']:p for p in compile_plans(rows)}
    for row in rows:
        if row['role']!='prefab':continue
        key=row['project']+'/'+row['prefab']
        plan=plans.setdefault(key,dict(templates=row['templates'],status='普通预览'))
        evidence='、'.join(row['templates']+row['children']) or 'RectTransform'
        records.append([row['project'],row['host'],row['author'],'prefab',evidence,
                        plan['status'],row['prefab'],''])
    return queue_page(records,plans)

def source(row,folder):
    opts=row['options']
    quote=json.dumps
    setup=[]
    for path in opts.get('activate',[]):
        setup.append('root.Find('+quote(path)+').gameObject.SetActive(true);')
    for path,value in opts.get('texts',{}).items():
        setup.append('{ var g=root.Find('+quote(path)+').GetComponent<Graphic>(); '
                     'g.GetType().GetProperty("text").SetValue(g,'+quote(value)+'); proof.Add(g); changes++; }')
    scale=None
    if "comparison" in opts:
        from comparison_capture import mock_code
        setup.append("""
        Transform locate(Transform owner, string label)
        {
            Transform result = null;
            foreach (var child in owner.GetComponentsInChildren<Transform>(true))
            {
                if (child.name != label) continue;
                if (result) throw new System.Exception("Duplicate node " + label);
                result = child;
            }
            if (!result) throw new System.Exception("Missing node " + label);
            return result;
        }
        """)
        setup.append(mock_code(opts["comparison"]))
        scale="""
        var scale = Mathf.Min(size.x / (size.x >= size.y ? __RH__f : __RW__f),
                              size.y / (size.x >= size.y ? __RW__f : __RH__f));
        """
        setup.append("""
        if (Mathf.Abs(canvasRect.rect.width * scale - size.x) > 0.5f ||
            Mathf.Abs(canvasRect.rect.height * scale - size.y) > 0.5f)
            throw new System.Exception("Unexpected canvas size");
        """)
    template=assemble("ugui", scale)
    ref=opts.get('reference',[0,0])
    x,y=map(float,ref)
    match=float(opts.get('match',0))
    if not (0<=match<=1 and ((x==y==0) or (0<x<=100000 and 0<y<=100000))):
        raise ValueError('Invalid reference or match')
    values=dict(WINDOW=quote(row['prefab']),OUT=quote(folder.as_posix()),BODY=quote(opts.get('body','')),
                FILL='true' if opts['fillRoot'] else 'false',CONTENT='\n'.join(setup),
                WIDTH=str(x)+'f',HEIGHT=str(y)+'f',MATCH=str(match)+'f')
    return re.sub(r'__(\w+?)__',lambda m:values.get(m[1],m[0]),template)
