"""dense.py ledger.csv video outdir: every transition, 15 frames from -8 to +11"""
import csv,sys,cv2,numpy as np,subprocess as sp,os
led,vid,out=sys.argv[1:4]; w,h=192,108; os.makedirs(out,exist_ok=True); R=list(csv.DictReader(open(led,encoding='utf-8-sig')))
D=(-8,-6,-5,-4,-3,-2,-1,0,1,2,3,4,6,8,11); need={int(r['frame_in'])+d for r in R[1:] for d in D}; got={}
p=sp.Popen(['ffmpeg','-v','error','-i',vid,'-vf',f'scale={w}:{h}:flags=area','-f','rawvideo','-pix_fmt','bgr24','-'],stdout=sp.PIPE); i=0
while len(b:=p.stdout.read(w*h*3))==w*h*3:
    if i in need: got[i]=np.frombuffer(b,np.uint8).reshape(h,w,3).copy()
    i+=1
rows=[]
for r in R[1:]:
    a=int(r['frame_in']); t=[got[a+d].copy() for d in D]; cv2.putText(t[0],f"{r['shot']} {r['transition']} {r['beat_in']}",(3,13),0,.45,(0,255,255),1,cv2.LINE_AA); cv2.rectangle(t[7],(0,0),(w-1,h-1),(0,255,0),1); rows.append(np.hstack(t))
for q in range(0,len(rows),16): cv2.imwrite(f'{out}/d{q//16}.jpg',np.vstack(rows[q:q+16]),[1,85])
print(i,len(rows))
