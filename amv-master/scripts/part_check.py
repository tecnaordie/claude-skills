"""part_check.py ledger.csv song.wav part.mp4 first_frame sheet.jpg: full decode, black/duplicate/jump list, audio lag, contact sheet of one part (60 fps)"""
import csv,sys,cv2,numpy as np,subprocess as sp
led,song,v,a0,out=sys.argv[1:6]; a0=int(a0); w,h=320,180
R=[int(r['frame_in'])-a0 for r in csv.DictReader(open(led,encoding='utf-8-sig'))]
p=sp.Popen(['ffmpeg','-v','error','-xerror','-hwaccel','cuda','-threads','4','-i',v,'-vf',f'scale={w}:{h}:flags=area:in_color_matrix=bt709','-f','rawvideo','-pix_fmt','bgr24','-'],stdout=sp.PIPE); F=[]
while len(b:=p.stdout.read(w*h*3))==w*h*3: F.append(np.frombuffer(b,np.uint8).reshape(h,w,3))
rc=p.wait(); n=len(F); d=[float(np.abs(F[i].astype(np.int16)-F[i-1]).mean()) for i in range(1,n)]
blk=[i+a0 for i in range(n) if F[i].max()<14]; dup=[i+1+a0 for i,x in enumerate(d) if x<.02 and F[i].max()>14]; cs={c for c in R}
jump=[(i+1+a0,round(x)) for i,x in enumerate(d) if x>45 and not any(abs(i+1-c)<=12 for c in cs)]
print('rc',rc,'frames',n,'black',blk[:12],'dup',dup[:10],'jumps away from cuts',jump)
def lab(i): g=F[i].copy(); cv2.putText(g,str(i+a0),(4,16),0,.5,(0,255,255),1); return g
q=[i for i in range(6,n,max(12,n//84))][:84]; q+=[q[-1]]*(-len(q)%7); cv2.imwrite(out,np.vstack([np.hstack([lab(i) for i in q[k:k+7]]) for k in range(0,len(q),7)]),[1,85])
au=lambda *x: np.frombuffer(sp.run(['ffmpeg','-v','error',*x,'-ac','1','-ar','48000','-f','f32le','-'],stdout=sp.PIPE).stdout,np.float32)
x=au('-i',v); y=au('-ss',f'{a0/60:.6f}','-t','6','-i',song); s=x[96000:144000]; c=np.correlate(y[96000-4800:144000+4800],s,'valid'); print('audio lag samples',int(c.argmax())-4800,'len',len(x)/48000,n/60)
print(sp.run(['ffprobe','-v','error','-select_streams','v','-show_entries','stream=width,height,r_frame_rate,color_space,color_transfer,color_primaries,bit_rate,profile,level','-of','compact',v],stdout=sp.PIPE,text=True).stdout)
