"""Read only the single local sofa mesh. No import into any Unity project."""
from pathlib import Path
import struct,zlib
from duo import HERE
def bake(path):
    raw=Path(path).read_bytes()
    assert raw.startswith(b'Kaydara FBX Binary') 
    fmt='<QQQB' if struct.unpack_from('<I',raw,23)[0]>=7500 else '<IIIB'
    step=struct.calcsize(fmt)
    arrays={}
    def visit(pos,end):
        while pos+step<=end:
            stop,count,length,n=struct.unpack_from(fmt,raw,pos)
            if not stop:return
            assert pos<stop<=end
            pos+=step
            key=raw[pos:pos+n].decode()
            pos+=n
            if key in ('Vertices','PolygonVertexIndex','UV','UVIndex') and key not in arrays:
                size,enc,nb=struct.unpack_from('<III',raw,pos+1)
                data=raw[pos+13:pos+13+nb]
                arrays[key]=struct.unpack('<'+str(size)+chr(raw[pos]),zlib.decompress(data) if enc else data)
            visit(pos+length,stop)
            pos=stop
    visit(27,len(raw))
    v,ix,uv,ui=[arrays[k] for k in ('Vertices','PolygonVertexIndex','UV','UVIndex')]
    assert len(ix)==len(ui)
    verts=[];face=[]
    for j,k in enumerate(ix):
        a=3*(~k if k<0 else k)
        b=2*ui[j]
        face.append((*v[a:a+3],*uv[b:b+2]))
        if k<0:
            for i in range(2,len(face)):verts.extend([face[0],face[i-1],face[i]])
            face=[]
    assert not face and len(verts)>0
    result=HERE/'sofa.meshbin'
    result.write_bytes(b''.join(struct.pack('<5f',*p) for p in verts))
    return result.as_posix()
