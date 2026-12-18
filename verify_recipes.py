"""Read-only static checks and optional standalone Roslyn compile. Never launches Unity."""
from adapters.libra.recipes import *
from edit_preview import source
import subprocess,tempfile,sys
def verify():
    plans=load(HERE/'simulation_plans.json')
    rows=load(HERE/'edit_manifest.json')
    expected=[r for r in rows if r.get('simulation') and r['role'] in ('window','prefab')]
    assert len(expected)==len(plans)
    codes={}
    known={r['project']+'/'+(r['host'] if r['role']=='window' else r['prefab']) for r in rows if r['role'] in ('window','prefab')}
    for plan in plans:
        if plan.get('redirect'): assert plan['redirect'] in known,plan['key']
    for r in expected:
        key=r['project']+'/'+(r['host'] if r['role']=='window' else r['prefab'])
        p=next(x for x in plans if x['key']==key)
        if 'skip' in p or 'block' in p:continue
        opts=p['options']; project=p['project']
        assert not opts.get('checkChildren'),key
        for path in [p['prefab'],opts['icon'],opts['photo'],*[m['prefab'] for m in opts.get('mounts',[])]]:
            assert local(project,path).is_file(),(key,path)
        if opts.get('model',{}).get('kind')=='avatar':
            for part in ['Female_Skeleton','Female_Cloth/LOD0/Female_Cloth_LOD0','Female_Head/LOD0/Female_Head_LOD0','Female_Hair/LOD0/Female_Hair_LOD0']:
                assert local(project,LIB+'libra_player/Female/'+part+'.prefab').is_file(),(key,part)
        code=source({**r,**p},HERE)
        assert not re.search('__([A-Z_]+)__',code)
        codes.setdefault((project,opts.get('model',{}).get('kind','ui')),code)
    print(len(plans),Counter(x['status'] for x in plans))
    if '--compile' not in sys.argv:return
    editor=Path('D:/Softwares/Unity/Editor/Data')
    api=editor/'MonoBleedingEdge/lib/mono/4.8-api'
    with tempfile.TemporaryDirectory() as tmp:
        for (project,kind),code in codes.items():
            refs=[api/f'{k}.dll' for k in ['mscorlib','System','System.Core','System.Xml','System.Runtime.Serialization','Facades/netstandard']]
            refs.extend((editor/'Managed/UnityEngine').glob('Unity*.dll'))
            refs.append(editor/'Managed/Newtonsoft.Json.dll')
            refs.extend(PROJECTS[project]/'Library/ScriptAssemblies'/f'{k}.dll' for k in ['UnityEngine.UI','Unity.TextMeshPro','Libra.Client'])
            f=Path(tmp)/'validate.cs'
            f.write_text(code.replace('if (Application.isPlaying)','class Audit { public object Run(){ if (Application.isPlaying)')+'}}',encoding='utf8')
            cmd=['dotnet',str(editor/'DotNetSdkRoslyn/csc.dll'),'-nologo','-nostdlib','-target:library','-warn:0',*['-r:'+str(path) for path in refs],str(f)]
            proc=subprocess.run(cmd,cwd=tmp,capture_output=True)
            if proc.returncode:
                print((proc.stdout+proc.stderr).decode('utf8','replace')[:1300]);raise SystemExit(1)
            print(project,kind,'compiled')
if __name__=='__main__':verify()
