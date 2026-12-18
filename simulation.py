"""Generate the ULoop work queue from static evidence, without starting Unity."""
import csv,re
from duo import HERE,PROJECTS,load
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
    from recipes import compile_plans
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
    import html,json
    page="""<!doctype html><meta charset=utf-8><title>ULoop 模拟清单</title>
<style>body{font:15px system-ui;color:#183349;background:#f2f6f8;margin:4%}select,input{padding:10px;margin:0 8px 14px 0;border:1px solid #bed1df;border-radius:6px}table{border-collapse:collapse;width:100%;background:white}td,th{text-align:left;padding:12px;border-bottom:1px solid #deeaef;overflow-wrap:anywhere}th{position:sticky;top:0;background:#156b66;color:white}td:first-child{width:8%}td:nth-child(2){width:22%}td:nth-child(5){width:26%}small{display:block;color:#547083}</style>
<h1>ULoop 模拟清单</h1><p>模拟配置 · 尚未运行 Unity · 共享界面按项目分别列出</p>"""
    for n,label in [(0,'项目'),(2,'作者'),(5,'状态')]:
        page+=f'<select data-col="{n}"><option value="">全部{label}</option>'+''.join('<option>'+html.escape(v)+'</option>' for v in sorted({row[n] for row in result}))+'</select>'
    page+=(HERE/'selection.html.in').read_text(encoding='utf8')
    tasks=[]
    page+='<input id="search" placeholder="宿主、资源或模拟依据"><b></b><table><thead><tr>'+''.join('<th>'+v+'</th>' for v in ['项目','宿主与资源','作者','类型','模拟依据','状态'])+'</tr></thead><tbody>'
    for row in sorted(result,key=lambda x:('旧报告' not in x[4],x[0],x[1])):
        key=row[0]+'/'+(row[1] if row[3]=='window' else row[6])
        tasks.append(dict(key=key,project=row[0],host=row[1],author=row[2],role=row[3],note=row[4],status=row[5],path=row[6],script=row[7],templates=by_key[key]['templates']))
        cells=list(map(html.escape,row))
        cells[1]+='<small>'+cells[6]+'</small>'
        page+='<tr>'+''.join('<td>'+v+'</td>' for v in cells[:6])+'</tr>'
    page+="""</tbody></table><script>
const tasks=__TASKS__,batch=initBatch(tasks,'simulation');
const records=Array.from(document.querySelectorAll('tbody tr'));
records.forEach((row,i)=>row.cells[1].append(batch.control(tasks[i])));
function filterRows(){let n=0;const term=document.getElementById('search').value.toLowerCase();
for(const row of document.querySelectorAll('tbody tr')){
row.hidden=!row.textContent.toLowerCase().includes(term)||Array.from(document.querySelectorAll('select')).some(s=>s.value&&s.value!==row.cells[s.dataset.col].textContent);
if(!row.hidden)n++}
batch.filter(tasks.filter((x,i)=>!records[i].hidden));
document.querySelector('b').textContent=n+' 项'}
document.getElementById('search').oninput=filterRows;
for(const s of document.querySelectorAll('select'))s.onchange=filterRows;
filterRows()</script>"""
    page=page.replace('__TASKS__',json.dumps(tasks,ensure_ascii=False).replace('<',r'\u003c'))
    return page
