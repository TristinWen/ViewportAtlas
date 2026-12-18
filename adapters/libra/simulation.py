"""Generate the ULoop work queue from static evidence, without starting Unity."""
import csv,re
from adapters.queue import queue_page
from adapters.libra.projects import PROJECTS
from duo import HERE,load
from collections import Counter

patterns=[
 ('动态文案',r'\.text\s*=(?!=)|\.SetText\('),
 ('动态图片',r'\.SetImage\(|\.sprite\s*=|\.texture\s*=|ImageDisplay\.SetData'),
 ('列表或子项',r'\.SetList\(|\.SetItems\(|\.AddItem\(|\.SetDataSource\(|\.SetItemCount\('),
 ('动画或进度',r'OnShowTweens|\.DOFade\(|ProgressBar|\.PlayAnimation\('),
 ('模型或相机',r'RTRenderer|\.SetModel\(|\.LoadModel\(|RenderTexture|AvatarRenderer'),
 ('参数或条件显示',r'\bmArgs\b|\.SetActive\(')]
def build(rows):
    old={(x['project'],x['host']):x for x in load(HERE/'bindings.json')['hosts']}
    legacy=set(load(HERE/'bindings.json')['dynamic'])
    result=[]
    for r in rows:
        if r['role'] not in ('window','prefab'):continue
        project,name,opts=r['project'],r['host'],r['options']
        root=PROJECTS[project]
        paths=set(old.get((project,name),{}).get('source',[]))
        if r.get('source'):paths.add(r['source'])
        code='\n'.join((root/f).read_text(encoding='utf-8-sig',errors='replace') for f in paths if (root/f).is_file())
        reasons=[k for k,pattern in patterns if re.search(pattern,code)]
        if name in legacy: reasons.insert(0,'旧报告提示需触发')
        if r.get('model'):reasons.append('3D模型')
        if r['children']:reasons.append('挂载子项')
        asset=root/r['prefab'].replace('Packages/com.withme8.libra/','Packages/libra/')
        if asset.is_file():
            data=asset.read_bytes()
            if re.search(rb'\n  (m_text|m_Text): *(?:[\'"]{2})?\r?\n',data):reasons.append('空文本槽')
            if b'm_Alpha: 0\n' in data or b'm_Alpha: 0\r\n' in data:reasons.append('透明组')
            if b'm_Texture: {fileID: 0}' in data:reasons.append('空纹理槽')
        if re.search('tips|toast|loading|reconnect|display|progress|guide|preview',name,re.I):
            reasons.append('提示、加载或预览类命名')
        if not reasons and not opts.get('needs'):continue
        r['simulation']=reasons
        state='待核对数据'
        if opts.get('texts') or opts.get('images') or opts.get('mounts'):state='已配模拟，待验证'
        model=opts.get('model',r.get('model')) or {}
        if model:state='已配模型，待验证' if model.get('path') or model.get('kind')=='avatar' else '待配模型'
        if r['children'] and not (opts.get('mounts') or opts.get('embedded')):state='待配挂点'
        if opts.get('needs'):state=opts['needs']
        if not r['prefab']:state='待定位资源'
        result.append([project,name,r['author'],r['role'],'、'.join(reasons),state,r['prefab'],r.get('source','')])
    from .recipes import compile_plans
    compiled=compile_plans(rows)
    by_key={p['key']:p for p in compiled}
    for record in result:
        key=record[0]+'/'+(record[1] if record[3]=='window' else record[6])
        plan=by_key[key]
        record[5]=plan['status']
        record[6]=plan['prefab']
        detail=plan.get('block') or plan.get('skip') or '、'.join(plan['templates'])
        if plan['options'].get('mounts'):
            detail+=' ｜ '+'、'.join(m['name'] for m in plan['options']['mounts'])
        record[4]+=' ｜ '+detail
    with (HERE/'ULoop模拟清单.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.writer(file)
        writer.writerow(['项目','宿主','作者','类型','模拟依据（静态候选）','状态（未运行）','资源','脚本'])
        writer.writerows(sorted(result,key=lambda x:('旧报告' not in x[4],x[0],x[1])))
    return queue_page(result,by_key)
