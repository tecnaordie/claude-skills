"""verify.py ledger.csv video outdir [w=320]: contact sheets of frames around every cut (-6,-3,-1,0,+2,+5) and shot middles (25/50/75/95%)."""
import csv,sys,cv2,numpy as np,subprocess as sp,os
led,vid,out=sys.argv[1:4]; w=int(sys.argv[4]) if len(sys.argv)>4 else 320; h=w*9//16
os.makedirs(out,exist_ok=True); R=list(csv.DictReader(open(led,encoding='utf-8-sig')))
want={}
for k,r in enumerate(R):
    a,b=int(r['frame_in']),int(r['frame_out'])
    want[k]=[max(0,a+d) for d in (-6,-3,-1,0,2,5)]+[int(a+(b-a)*q) for q in (.25,.5,.75)]+[b-14 if b-a>34 else b-8]
need=set(sum(want.values(),[])); got={}
p=sp.Popen(['ffmpeg','-v','error','-i',vid,'-vf',f'scale={w}:{h}:flags=area','-f','rawvideo','-pix_fmt','bgr24','-'],stdout=sp.PIPE); i=0
while len(b:=p.stdout.read(w*h*3))==w*h*3:
    if i in need: got[i]=np.frombuffer(b,np.uint8).reshape(h,w,3).copy()
    i+=1
print('decoded frames',i,'expected',R[-1]['frame_out']); assert i==int(R[-1]['frame_out'])
rows=[]
for k,r in enumerate(R):
    t=[]
    for f in want[k]:
        g=got[f].copy(); cv2.putText(g,f"{k+1} f{f}",(3,13),0,.42,(0,255,255),1,cv2.LINE_AA); t.append(g)
    cv2.rectangle(t[3],(0,0),(w-1,h-1),(0,255,0),2); rows.append(np.hstack(t))
for q in range(0,len(rows),10): cv2.imwrite(f'{out}/cuts_{q//10:02d}.jpg',np.vstack(rows[q:q+10]),[1,86])
