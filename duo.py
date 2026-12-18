import json, subprocess
from pathlib import Path
from PIL import Image, ImageStat
HERE = Path(__file__).resolve().parent
PROJECTS = {
    'Hometown': Path('D:/Hometown/Hometown/Hometown.Unity'),
    'LoveHouse': Path('D:/LoveHouse/LoveHouse.Unity'),
    'ChatRoom': Path('D:/ChatRoom/ChatRoom.Unity')
}
SIZES = {'A': [1125, 2436], 'B': [1878, 2670], 'C': [2670, 1878]}
def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def save(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

def call(project,*args):
    p = subprocess.run(['uloop','--project-path',str(PROJECTS[project]),*map(str,args)],
        capture_output=True,encoding='utf-8',errors='replace',timeout=50)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[:900])
    result = json.loads(p.stdout)
    if result.get('Success') is False or result.get('TimedOut'):
        raise RuntimeError(str(result.get('ErrorMessage') or result.get('Message') or result)[:900])
    return result

def image_gate(path,key,slot=None):
    with Image.open(path) as im:
        if list(im.size)!=SIZES[key]:
            raise RuntimeError('截图像素尺寸不符')
        def check(region):
            sample = region.convert('RGB').resize((96,96))
            if max(ImageStat.Stat(sample).stddev)<4 or sample.convert('L').entropy()<.45:
                raise RuntimeError('空图或画面信息过少')
        check(im)
        if slot:
            x,y,a,b = map(round,slot)
            box = max(0,x),max(0,y),min(im.width,a),min(im.height,b)
            if box[2]-box[0]<16 or box[3]-box[1]<16:
                raise RuntimeError('模型区域不在可见范围')
            check(im.crop(box))

