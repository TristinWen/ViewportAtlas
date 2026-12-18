"""Build an offline, project-specific host manifest. Never invokes Unity."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from duo import HERE, PROJECTS, load, save

def child_path(path):
    return bool(re.search(r'(?i)(item|panel|cell|widget|template)[0-9]*[.]prefab$',path) or re.search(r'(?i)(?:^|[/_])(?:item|panel|cell|subpanel|widget|template)(?:[/_.]|$)',path))

def classify(path):
    if path.startswith('Packages/com.unity.') or re.search(r'(?i)/(?:Scene_Fruit_|UICamera|fx_)',path):return 'support'
    if child_path(path) or re.match(r'(?i)(btn|img|common_tipsbg|bg_|progress_bar|libra_progress_bar|forest_point_|player_skin_suit_child)',Path(path).stem):return 'child'
    return 'prefab'

def prefabs(root):
    roots=['Assets',*[str(p.relative_to(root)) for p in (root/'Packages').iterdir()
                      if p.is_dir() and (p/'package.json').exists()]]
    files=subprocess.run(['rg','--files','--no-ignore','-g','*.prefab',*roots],
                         cwd=root,capture_output=True,encoding='utf8',check=True)
    for file in sorted(files.stdout.splitlines()):
        path=Path(file)
        if any(part.endswith('~') or part in ('Editor','Tests') for part in path.parts):
            continue
        if re.search(r'(?i)(?:^Packages/com[.]unity[.]|/(effect|sfx|libra_sfx|PsdMap)/)',path.as_posix()): continue
        data=(root/path).read_bytes()
        rect=b'\nRectTransform:' in data
        if not rect and b'PrefabInstance:' not in data:
            continue
        if rect and not re.search(rb'\nRectTransform:\r?\n(?:(?!\n---).)*?m_Father: \{fileID: 0\}',data,re.S):
            if b'PrefabInstance:' not in data:
                continue
        elif not rect and not re.search('ui|window|popup|dialog|screen|hud',file,re.I):
            continue
        if path.parts[0]=='Packages':
            name=load(root/'Packages'/path.parts[1]/'package.json')['name']
            path=Path('Packages',name,*path.parts[2:])
        yield path.as_posix()

def scan():
    config=load(HERE/'edit_rules.json')
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([sys.executable,str(HERE/'inventory.py')],cwd=temp,check=True)
        registry=load(Path(temp)/'inventory.json')
    previous=load(HERE/'bindings.json')['hosts']
    rows=[]
    for project in config['projects']:
        registered={r['window']:r for r in registry[project.replace('ChatRoom','Chatroom')]}
        paths=set()
        existing={h['host']:h for h in previous if h['project']==project and h['host'] in registered}
        for key in registered:
            existing.setdefault(key,dict(host=key,project=project,children=[]))
        for host in existing.values():
            if host['project']!=project: continue
            name=host['host']
            reg=registered.get(name,{})
            opts={**config.get('fixtures',{}).get(name,{}),**config['overrides'].get(project+'/'+name,{})}
            path=opts.get('prefab',reg.get('path',''))
            if path: paths.add(path)
            rows.append(dict(project=project,host=name,prefab=path,role=opts.get('role','support' if name.endswith('WindowBase') and not path else 'window'),
                        source=reg.get('source',''),author=reg.get('author','未署名'),children=host['children'],
                        model=config['hostModels'].get(name),**{'options':opts}))
        paths.update(m['prefab'] for r in rows if r['project']==project for m in r['options'].get('mounts',[]))
        for path in prefabs(PROJECTS[project]):
            if path in paths: continue
            opts=config['overrides'].get(project+'/'+path,{})
            role=opts.get('role',classify(path))
            rows.append(dict(project=project,host=Path(path).stem,prefab=path,role=role,
                         author=opts.get('author','未署名'),children=[],model=opts.get('model'),options=opts))
    from simulation import build
    from edit_preview import update_report
    update_report([],[],build(rows))
    save(HERE/'edit_manifest.json',rows)
    print('Manifest:',len(rows),'entries')

if __name__=='__main__':
    import argparse
    from settings import options
    options(argparse.ArgumentParser())
    scan()
