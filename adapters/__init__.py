"""Shared adapter selection and isolated output workspaces."""
from pathlib import Path
from importlib import import_module
import hashlib
from duo import HERE, PROJECTS, load

def assemble(name, scale=None):
    folder=Path(__file__).parent/name
    code=(HERE/'edit.cs.txt').read_text(encoding='utf8')
    for part in ('header','scale','setup'):
        block=scale if part=='scale' and scale else (folder/(part+'.cs.txt')).read_text(encoding='utf8')
        code=code.replace('//'+part.upper(),block)
    for part in ('allocate','release'):
        hook=folder/(part+'.cs.txt')
        code=code.replace('//'+part.upper(),hook.read_text(encoding='utf8') if hook.exists() else '')
    return code

def adapter_for(row):
    name=row.get('adapter','libra')
    if name not in ('ugui','libra'):
        raise ValueError('Unsupported adapter: '+name)
    return import_module('adapters.'+name)

def workspace(args):
    root=Path(args.root).resolve() if args.root else None
    name=args.adapter
    if name=='auto':
        name='libra'
        if root and not (Path(__file__).parent/'libra/projects.py').exists():
            name='ugui'
        elif root:
            from .libra.projects import PROJECTS as configured
            if root not in configured.values():name='ugui'
    adapter=adapter_for({'adapter':name})
    if name=='libra':
        if args.config:raise ValueError('--config requires ugui')
        if root and root not in adapter.PROJECTS.values():
            raise ValueError('Configure the project in ~/.viewportatlas/libra-projects.json or use --adapter ugui')
        PROJECTS.update(adapter.PROJECTS)
        rules=adapter.rules()
        if root and hasattr(args,'project'):
            args.project=next(k for k,v in adapter.PROJECTS.items() if v==root)
        return adapter,HERE,rules
    if not root or not (root/'Assets').is_dir() or not (root/'ProjectSettings/ProjectVersion.txt').is_file():
        raise ValueError('--root must point to a Unity project with Assets and ProjectSettings')
    PROJECTS[root.name]=root
    if hasattr(args,'project') and args.project and args.project!=root.name:
        raise ValueError('--project must match the project folder name '+root.name)
    key=hashlib.sha256(str(root).encode()).hexdigest()[:16]
    out=HERE/'workspaces'/key
    out.mkdir(parents=True,exist_ok=True)
    rules=adapter.rules(root,load(Path(args.config)) if args.config else {})
    print('UGUI',root,'->',out)
    return adapter,out,rules
