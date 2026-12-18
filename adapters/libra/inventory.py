import re,json,subprocess
from pathlib import Path
out={}
from adapters.libra.projects import PROJECTS
projects={k.replace('ChatRoom','Chatroom'):v for k,v in PROJECTS.items()}
for name,root in projects.items():
 p=Path(root)
 def read(f):return f.read_text(encoding='utf-8-sig',errors='replace')
 def files(roots,ext):
  return [p/f for f in subprocess.run(['rg','--files',*roots,'-g',ext],cwd=p,encoding='utf8',stdout=subprocess.PIPE).stdout.splitlines()]
 sources={str(f.relative_to(p)):read(f) for f in files(['Assets/Scripts','Packages/libra/Game/Client','Packages/libra/Base/Client'],'*.cs') if 'Generated' not in str(f) and f.stat().st_size < 400000}
 constants={k:v for s in sources.values() for k,v in re.findall(r'\b(\w+)\s*=\s*"([^"]+\.prefab)"',s)}
 declared={}
 for f,s in sources.items():
  for k in re.findall(r'class\s+(\w+)\s*(?:<[^>{}]+>)?\s*:\s*[^\n{]+Window\b',s):
   declared[k]=(f,(re.search(r'Author\s*:\s*([^\r\n]+)',s,re.I) or [None,'未署名'])[1].strip())
 regs={}
 for s in sources.values():
  for k,v in re.findall(r'Add(?:Framework)?Window<(\w+)>\s*\(\s*([\w.]+|"[^"]+")',s):
   if re.search(r'\.(?:ResPath|ResName)$',v):
    owner,member=v.split('.',1)
    owner_files=[text for file,text in sources.items() if Path(file).stem==owner]
    matches={m for text in owner_files for m in re.findall(r'\b'+re.escape(member)+r'\s*=\s*([^;]+)',text)}
    if len(matches)!=1:continue
    v=matches.pop().strip()
   if v.startswith('"'):
    v=v.strip('"')
   elif v.split('.')[-1] in ('ResPath','ResName'):
    continue
   else:
    v=constants.get(v.split('.')[-1],'')
   if v:regs[k]=v
 rows=[]
 for k in sorted(set(declared)|set(regs)):
  f,author=declared.get(k,('','未署名'))
  v=regs.get(k,'')
  path=next((x for x in ['Assets/Res/'+v,'Packages/libra/Res/'+v] if (p/x).is_file()),'')
  if not path:
   guess=re.sub(r'[^a-z]','',k.lower().removesuffix('window').removesuffix('ui'))
   # Resolve direct window registrations first. Unresolved entries remain visible in coverage.
  rows.append(dict(window=k,author=author,source=f,path=path.replace('Packages/libra/','Packages/com.withme8.libra/'),group='Libra' if path.startswith('Packages/') else name))
 out[name]=rows
 print(name,len(rows),sum(bool(r['path']) for r in rows),flush=True)
import sys
(Path(sys.argv[1])/'inventory.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')

