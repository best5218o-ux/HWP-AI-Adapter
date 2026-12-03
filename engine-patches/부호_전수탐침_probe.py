import sys,os,struct,json
sys.path.insert(0,'hwpai_v9/app'); sys.path.insert(0,'hwpai_v9/tests')
os.environ.setdefault('HWPAI_RHWP_CORE','c103_pkg')
import test_hwp3 as T
from hwpai import hwp3
from hwpai.engines import RhwpWasmEngine
from hwpai.hwpx import read_hwpx
def para1(units,nch,first):
    return (b"\0" if first else b"\1")+struct.pack("<HH",nch,0)+b"\0\0"+b"\0\0\0\0"+b"\0"+T.CS+(T.PS if first else b"")+units
res={}
with RhwpWasmEngine() as e:
    for base in range(0,0x10000,4096):
        codes=[c for c in range(base,base+4096) if c>=0x80]
        body=b""
        for k,c in enumerate(codes):
            s=[ord(x) for x in "%04X:"%c]+[c,13]
            body+=para1(T.text(s),len(s),k==0)
        open('p.hwp','wb').write(T.build(body))
        r=e._convert_inner('p.hwp','p.hwpx',timeout=300)
        if not r.get('ok'): print(hex(base),'FAIL',str(r.get('error'))[:80]); continue
        d=read_hwpx('p.hwpx')
        for b in d.blocks:
            t=getattr(b,'text','')
            if len(t)>=5 and t[4]==':':
                res[int(t[:4],16)]=t[5:]
        print(hex(base),len(res),flush=True)
json.dump({str(k):v for k,v in res.items()},open('engine_map.json','w'))
mine={c:hwp3.hchar(c) for c in range(0x80,0x10000)}
unk=[c for c in mine if res.get(c) in ('□','',None) and mine[c] not in ('□','')]
diff=[c for c in mine if c in res and res[c] not in('□','') and mine[c]!='□' and res[c]!=mine[c]]
print('engine unknown but reader known',len(unk),'both known differ',len(diff),'missing',sum(1 for c in mine if c not in res))
json.dump({'unk':unk,'diff':diff},open('cmp.json','w'))
