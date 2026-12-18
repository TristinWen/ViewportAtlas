from settings import selection

def queue_page(result,by_key):
    import html,json
    page="""<!doctype html><meta charset=utf-8><title>ULoop 模拟清单</title>
<style>body{font:15px system-ui;color:#183349;background:#f2f6f8;margin:4%}select,input{padding:10px;margin:0 8px 14px 0;border:1px solid #bed1df;border-radius:6px}table{border-collapse:collapse;width:100%;background:white}td,th{text-align:left;padding:12px;border-bottom:1px solid #deeaef;overflow-wrap:anywhere}th{position:sticky;top:0;background:#156b66;color:white}td:first-child{width:8%}td:nth-child(2){width:22%}td:nth-child(5){width:26%}small{display:block;color:#547083}</style>
<h1>ULoop 模拟清单</h1><p>模拟配置 · 尚未运行 Unity · 共享界面按项目分别列出</p>"""
    for n,label in [(0,'项目'),(2,'作者'),(5,'状态')]:
        page+=f'<select data-col="{n}"><option value="">全部{label}</option>'+''.join('<option>'+html.escape(v)+'</option>' for v in sorted({row[n] for row in result}))+'</select>'
    page+=selection()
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
