import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
SIZES={}
NAMES=[]
ACTIVE={}
def configure(profile=None,guide=None):
    config=json.loads((ROOT/'settings.json').read_text(encoding='utf-8-sig'))
    name=profile or config['profile']
    screens=config['profiles'].get(name)
    if not screens:raise ValueError(f"未知或空方案 {name}，可选 {list(config['profiles'])}")
    doc=ROOT/(guide or config['guide'])
    if doc.suffix.lower()!='.md' or not doc.is_file():raise ValueError(f'执行文档不存在 {doc}')
    modes={'portrait':0,'landscape':1,'widePortrait':2}
    ref=config['reference']
    rw,rh=ref
    if not all(type(n)==int and 0<n<=16384 for n in ref) or rw>rh:raise ValueError('reference 应为竖屏设计尺寸')
    sizes={};labels=[];variants=[]
    for index,(label,w,h,mode) in enumerate(screens):
        if not isinstance(label,str) or not label.strip() or mode not in modes or not all(type(n)==int and 0<n<=16384 for n in (w,h)) or (w>h)!=(mode=='landscape'):
            raise ValueError(f'分辨率或布局无效 {label} {w}x{h} {mode}')
        sizes[str(index)]=[w,h];labels.append(label);variants.append(modes[mode])
    text=doc.read_text(encoding='utf-8-sig')
    SIZES.clear();SIZES.update(sizes);NAMES[:]=labels
    ACTIVE.update(profile=name,guide=doc.name,text=text,ref=ref,variants=variants,
                  labels=[f'{label} · {w} × {h}' for label,w,h,_ in screens],
                  signature=hashlib.sha256(json.dumps([name,ref,screens]).encode()).hexdigest()[:16])

def selection():
    s=(ROOT/'selection.html.in').read_text(encoding='utf8')
    return s.replace('__CONFIG__',json.dumps(ACTIVE).replace('<',r'\u003c'))
def options(parser):
    parser.add_argument('--profile',help='settings.json 中的分辨率方案')
    parser.add_argument('--guide',help='随报告和 ZIP 分发的 Markdown 执行文档')
    parser.add_argument('--adapter',choices=['auto','ugui','libra'],default='auto')
    parser.add_argument('--root',help='Unity project root')
    parser.add_argument('--config',help='Optional generic UGUI JSON overrides')
    args=parser.parse_args()
    configure(args.profile,args.guide)
    print(ACTIVE['profile'],ACTIVE['labels'],ACTIVE['guide'])
    return args
configure()
