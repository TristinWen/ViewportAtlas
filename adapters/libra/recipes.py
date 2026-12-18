"""Compile project-local fixture plans. No editor connection."""
import re
from collections import defaultdict,Counter
from pathlib import Path
from adapters.libra.projects import PROJECTS
from duo import HERE,load,save
from .facility_fixture import bake

LIB='Packages/com.withme8.libra/Res/'
UI=LIB+'libra_ui_prefab/'
SOFA=Path('D:/Hometown/AssetsLibrary/AssetsLibrary.Unity/Assets/Art/Facilities/Sofas/chat_01_3d_sofa4_01/chat_01_3d_sofa4_01.fbx')
def local(project,path):
    return PROJECTS[project]/path.replace('Packages/com.withme8.libra/','Packages/libra/').replace('Packages/com.withme8.libra.launcher/','Packages/libra.launcher/')
def norm(s):return re.sub('[^a-z0-9]','',s.lower())
def tree(file):
    names={};parents={};refs={};objects={}
    for block in file.read_text(encoding='utf-8-sig',errors='replace').split('--- !u!')[1:]:
        head=block.splitlines()[0].split()
        if len(head)<2:continue
        fid=head[1][1:]
        if head[0]=='1':
            m=re.search(r'\n  m_Name: (.*)',block)
            if m:names[fid]=m[1].strip()
        else:
            m=re.search(r'm_GameObject: \{fileID: (-?\d+)',block)
            if not m:continue
            objects[fid]=m[1]
            if head[0] in ('224','4'):
                f=re.search(r'm_Father: \{fileID: (-?\d+)',block)
                if f:parents[m[1]]=f[1]
            elif head[0]=='114':
                for key,value in re.findall(r'\n  ([A-Z]\w+): \{fileID: (-?\d+)\}',block):
                    refs[key]=value
    paths=defaultdict(set);byid={}
    for obj in names:
        chain=[];cur=obj
        while cur in names and parents.get(cur,'0')!='0' and len(chain)<60:
            chain.append(names[cur]);cur=objects.get(parents[cur])
        if chain and cur in names:
            byid[obj]='/'.join(reversed(chain))
            paths[norm(names[obj])].add(byid[obj])
    for key,fid in refs.items():
        obj=objects.get(fid,fid)
        if obj in byid:paths[norm(key)].add(byid[obj])
    for obj,label in names.items():
        if obj not in byid and obj in parents and parents[obj]!='0':
            paths[norm(label)].add('@'+label)
    return {k:next(iter(v)) for k,v in paths.items() if len(v)==1}

def compile_plans(rows, persist=True):
    rules=load(HERE/'edit_rules.json')
    bindings=load(HERE/'bindings.json')
    legacy=defaultdict(list);children=bindings['items']
    for project,host,target,file in bindings['mounts']:
        legacy[project,host].append((target,file))
    index=defaultdict(set)
    for x in rows:
        if x['prefab']:index[x['project'],Path(x['prefab']).name].add(x['prefab'])
    plans=[];seen={};mesh=bake(SOFA) if SOFA.is_file() else ''
    for r in sorted(rows,key=lambda x:x['role']!='window'):
        if not r.get('simulation') or r['role'] not in ('window','prefab'):continue
        project,name=r['project'],r['host']
        key=project+'/'+(name if r['role']=='window' else r['prefab'])
        opt={**r['options'],**rules['overrides'].get(key,{})}
        path=r['prefab'] or rules['resolve'].get(name,'')
        if name=='BagMainUIWindow' and project=='LoveHouse':path='Assets/Res/ui_prefab/ui_love_bag_main.prefab'
        path=opt.get('prefab',path)
        plan=dict(key=key,host=name,project=project,prefab=path,options=opt,templates=[],status='已配置 · 未实拍')
        plans.append(plan)
        if name in rules['bases']:
            plan.update(skip='基类，由具体子类覆盖',status='基类');continue
        if name in rules['parts']:
            plan.update(skip='随宿主 '+rules['parts'][name],redirect=project+'/'+rules['parts'][name],status='随宿主挂载');continue
        if not path or not local(project,path).is_file():
            alternatives=[q for q in PROJECTS if path and local(q,path).is_file()]
            plan.update(block='本项目无对应资源 '+(path or name)+'；可对照 '+','.join(alternatives),status='项目缺资源');continue
        if (project,path) in seen and (r['role']=='prefab' or name=='BagMainUIWindow'):
            plan.update(skip='同资源 '+seen[project,path],redirect=project+'/'+seen[project,path],status='合并入口');continue
        seen[project,path]=name
        nodes=tree(local(project,path))
        def node(n):return nodes.get(norm(n))
        tags=plan['templates']
        tags.append('可见态')
        for signal,template in rules['signals'].items():
            if signal in r['simulation'] and template not in tags:tags.append(template)
        opt['auto']=True
        opt['hidden']=rules.get('hidden',{}).get(name,[])
        design=rules.get('layouts',{}).get(name)
        if design=='full':opt.setdefault('layout','full')
        elif design and node(design) and not node(design).startswith('@'):
            opt.setdefault('layout','partial')
            opt.setdefault('body',node(design))
        elif 'layout' not in opt:
            opt['layout']='auto'
        opt['title']=rules['titles'].get(name,'')
        opt['icon']=LIB+'libra_ui_texture/reward/gold_coin.png'
        opt['photo']=LIB+'libra_ui_texture/ui_treasure/treasure_cp_reward_banner_bg.png'
        if not local(project,opt['photo']).is_file():opt['photo']=opt['icon']
        if name in rules['rawTargets']:
            opt['rawTarget']=node(rules['rawTargets'][name])
            tags.append('图片样例')
        if name=='FullScreenVideoWindow':
            opt['videoTarget']=node('VideoImg')
            tags.append('视频静帧替代')
        if name=='SceneInteractiveWindow' and node('QuickTeleportNode'):
            opt['activate']=[node('QuickTeleportNode')]
        if name=='ImageDisplayWindow':
            opt.pop('needs',None);opt['display']=node('ScrollView');tags.append('来源图片')
        if name=='LoadingWindow':
            opt.pop('needs',None);opt['fade']=True;tags.append('淡入中间帧')
        if name=='UITipsImgWindow' and node('txt_content'):
            opt['texts']={node('txt_content'):'获得奖励 × 12'}
            if node('img_icon'):opt['images']={node('img_icon'):opt['icon']}
        mounts=list(opt.get('mounts',[]))
        def mount(at,asset,child=None):
            if not at or not asset or not local(project,asset).is_file():return False
            if not any(m['at']==at for m in mounts):
                mounts.append(dict(at=at,prefab=asset,name=child or Path(asset).stem))
            return True
        def unique(file):
            matches=index[project,file]
            return next(iter(matches)) if len(matches)==1 else None
        for target,file in rules['mounts'].get(name,{}).items():
            mount(target if target=='.' else node(target),file if file.startswith('Assets/') else UI+file if '/' in file else unique(file))
        for target,file in legacy[project,name]:
            mount(node(target),unique(file))
        if not mounts and r['children']:
            for child in r['children']:
                targets=rules['childTargets'].get(child,['node_content','Content'] if child.endswith('Item') else [])
                for target in targets:
                    at=node(target) if target not in ('.','$scroll') else target
                    if mount(at,unique(children.get(child,''))):break
                if mounts:break
        for parent in mounts.copy():
            for target,file in rules['nested'].get(parent['name'],{}).items():
                sub=tree(local(project,parent['prefab'])).get(norm(target))
                if sub and not sub.startswith('@') and not parent['at'].startswith('@'):
                    mount(parent['at']+'/'+parent['name']+'/'+sub,unique(file))
        model=dict(opt.get('model',rules['hostModels'].get(name,r.get('model'))) or {})
        if name=='FacilityShopConfirmPurchaseWindow':model={'kind':'facility'}
        if model:
            slot=rules['slots'].get(name,'RawImageRenderer')
            if not node(slot):
                target,file=rules['modelMounts'].get(name,('',''))
                meta=Path(str(local(project,UI+file))+'.meta')
                guid=re.search(r'^guid: (\w+)',meta.read_text(encoding='utf8'),re.M) if meta.is_file() else None
                if guid and ('m_SourcePrefab: {fileID: 100100000, guid: '+guid[1]+',') in local(project,path).read_text(encoding='utf8'):
                    opt['embedded']=True
                elif not mount(node(target),UI+file):plan['block']='模型槽位未定位 '+slot
            model['slot']=slot
            if model['kind']=='facility':
                model.update(path=mesh,texture=SOFA.with_name(SOFA.stem+'_D.png').as_posix(),yaw=150,elevation=15)
                if not mesh or not Path(model['texture']).is_file():plan['block']='设施样例资源缺失'
            opt['model']=model
            tags.append('设施模型' if model['kind']=='facility' else '角色模型')
        if mounts:opt['mounts']=mounts;tags.append('宿主挂载')
        if r['children'] or '列表' in tags:
            opt['listSample']=True
            opt['checkChildren']=bool(r['children'] and not mounts and not opt.get('embedded'))
            if opt['checkChildren']:tags.append('现场查找列表模板')
        if '动画' in tags:opt.setdefault('particleTime',0.65)
        opt.update(rules['overrides'].get(key,{}))
        if plan.get('block'):plan['status']='待补资源'
    if persist:save(HERE/'simulation_plans.json',plans)
    return plans
if __name__=='__main__':
    plans=compile_plans(load(HERE/'edit_manifest.json'))
    print(Counter(x['status'] for x in plans))
    print([(x['project'],x['host'],x.get('block')) for x in plans if x.get('block')])
