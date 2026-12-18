"""Local-only quick previews. Keep completed runs separate from report inputs."""
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from settings import ACTIVE, SIZES

MARKER = '.viewportatlas-complete'
RUN = re.compile(r'\d{8}-\d{6}-\d{6}')

def plain(path):
    return not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)() and not (getattr(path.lstat(),'st_file_attributes',0) & 1024)

def prune(root, keep):
    if keep < 1 or not root.exists() or not plain(root):
        return
    runs = sorted((d for d in root.iterdir() if RUN.fullmatch(d.name) and plain(d)
                   and d.is_dir() and (d/MARKER).is_file() and plain(d/MARKER)), reverse=True)
    for d in runs[keep:]:
        try:
            if (d/MARKER).read_bytes() != b'quick-v1':
                continue
            for folder in d.iterdir():
                if not folder.name.isdigit() or not plain(folder) or not folder.is_dir():
                    continue
                for f in folder.iterdir():
                    if plain(f) and f.is_file() and re.fullmatch(r'([0-9]+\.(png|json)|preview\.jpg)',f.name):
                        f.unlink()
                if not any(folder.iterdir()):
                    folder.rmdir()
            for name in ('pending.json','results.json','preview.jpg',MARKER):
                f=d/name
                if f.is_file() and plain(f):
                    f.unlink()
            if not any(d.iterdir()):
                d.rmdir()
        except OSError as exc:
            print('Cleanup skipped', d, exc)

def font(size):
    for name in ('msyh.ttc','simhei.ttf','DejaVuSans.ttf'):
        try:
            return ImageFont.truetype(name,size)
        except OSError:
            pass
    return ImageFont.load_default()

def stitch(row):
    paths=[Path(f) for f in row['screenshots']]
    height=620
    widths=[max(260,min(960,round(height*w/h))) for w,h in SIZES.values()]
    cols=min(3,len(paths))
    widths=[max(widths[i::cols]) for i in range(cols)]
    canvas=Image.new('RGB',(sum(widths)+16*(cols+1),64+((len(paths)+cols-1)//cols)*680),'#172430')
    draw=ImageDraw.Draw(canvas)
    draw.text((16,10),row['project']+' / '+row['title'],font=font(26),fill='white')
    for i,path in enumerate(paths):
        c=i%cols
        x=sum(widths[:c])+16*(c+1)
        y=56+680*(i//cols)
        label=ACTIVE['labels'][i]
        draw.text((x,y),label,font=font(17),fill='#98e1db')
        with Image.open(path) as im:
            im.thumbnail((widths[c],height),Image.Resampling.LANCZOS)
            canvas.paste(im,(x+(widths[c]-im.width)//2,y+38+(height-im.height)//2))
    output=paths[0].parent/'preview.jpg'
    canvas.save(output,quality=93,subsampling=0)
    row['preview']=output.as_posix()
    print(row['title'], output,flush=True)

def finish(out,rows,keep):
    if not rows:
        (out/MARKER).write_bytes(b'quick-v1')
        return
    if 1<len(rows)<=10:
        thumbs=[]
        for r in rows:
            with Image.open(r['preview']) as im:
                im.thumbnail((1100,460),Image.Resampling.LANCZOS)
                thumbs.append(im.copy())
        summary=Image.new('RGB',(max(t.width for t in thumbs),sum(t.height for t in thumbs)),'#172430')
        y=0
        for t in thumbs:
            summary.paste(t,(0,y))
            y+=t.height
        summary.save(out/'preview.jpg',quality=92)
        print('Overview:',out/'preview.jpg')
    (out/MARKER).write_bytes(b'quick-v1')
    prune(out.parent,keep)
