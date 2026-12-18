import json, glob, subprocess, re
T=json.load(open('times.json')); X=0.4
def raw(n): return glob.glob(f'raw/{n}/*.webm')[0]
def run(a): subprocess.run(a, check=True, stderr=subprocess.DEVNULL)
VF='scale=1920:1080,fps=30,format=yuv420p'
def piece(out, src, ss, dur, extra=''):
    run(['ffmpeg','-y','-ss',str(ss),'-i',src,'-t',str(dur),'-vf',f'{VF},tpad=stop_mode=clone:stop_duration={dur}{extra},trim=duration={dur}','-an','-c:v','libx264','-crf','16','-preset','veryfast',out])
FONT="fontfile='C\\:/Windows/Fonts/georgia.ttf'"
tag=f",drawtext={FONT}:text='time cut':fontsize=30:fontcolor=0x0f1113:box=1:boxcolor=0xf4f1ea@0.9:boxborderw=14:x=60:y=60"
P=[]
def add(name, *a, **k): piece(f'p_{name}.mp4', *a, **k); P.append((name, a[2]))
add('t0', raw('T0'), 0, 3.5)
add('d',  raw('D'), 1.0, 9.5)
add('t1', raw('T1'), 0, 6.5)
add('t2', raw('T2'), 0, 4.0)
add('a',  raw('A'), 1.5, 22.0)
add('c',  raw('C'), 1.0, 22.0)
add('t3', raw('T3'), 0, 3.5)
c=T['click']; w=T['wait_start']; dn=T['done']; e=T['end']
piece('b1.mp4', raw('Bm'), max(0,c-3.5), (w-c)+3.5+6)

import shutil; shutil.copy('b1.mp4','p_b.mp4')
bd=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0','p_b.mp4']))
P.append(('b',bd))
# side by side
sd=10.0; ss=max(0,c-3)
run(['ffmpeg','-y','-ss',str(ss),'-i',raw('Bm'),'-ss',str(ss),'-i',raw('Bj'),'-t',str(sd),'-filter_complex',
 f"[0]scale=960:540,fps=30[l];[1]scale=960:540,fps=30[r];[l][r]hstack,pad=1920:1080:0:270:color=0x0f1113,"
 f"drawtext={FONT}:text='?as=maya':fontsize=34:fontcolor=white:x=60:y=200,drawtext={FONT}:text='?as=jonas':fontsize=34:fontcolor=white:x=1020:y=200,format=yuv420p,trim=duration={sd}",
 '-an','-c:v','libx264','-crf','16','-preset','veryfast','p_s.mp4'])
P.append(('s',sd))
add('t4', raw('T4'), 0, 9.5)
# xfade chain
starts=[]; t=0
for i,(n,d) in enumerate(P): starts.append(t); t+=d-X
total=t+X
ins=[]; 
for n,_ in P: ins+=['-i',f'p_{n}.mp4']
fc=[]; prev='[0]'; acc=P[0][1]
for i in range(1,len(P)):
    o=f'[v{i}]'; fc.append(f'{prev}[{i}]xfade=transition=fade:duration={X}:offset={acc-X:.3f}{o}'); prev=o; acc+=P[i][1]-X
st=dict(zip([n for n,_ in P],starts))
vo=[('d',st['t0']+0.4),('t1',st['t1']+0.3),('a',st['a']+0.3),('c',st['c']+0.3),('b',st['t3']+0.4),('s',st['s']+0.3),('e',st['t4']+0.3)]
segs=dict(json.load(open('segs.json')))
k=len(P)
for j,(n,off) in enumerate(vo):
    ins+=['-i',f'vo_{n}.wav']; fc.append(f'[{k+j}]adelay={int(off*1000)}:all=1[a{j}]')
fc.append(''.join(f'[a{j}]' for j in range(len(vo)))+f'amix=inputs={len(vo)}:normalize=0,apad,atrim=duration={total:.3f}[aud]')
# captions
def dur(n): return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',f'vo_{n}.wav']))
cues=[]
for n,off in vo:
    txt=segs[n]; parts=[p for p in re.split(r'(?<=[.!?:])\s+',txt) if p]; L=sum(len(p) for p in parts); t0=off; D=dur(n)
    for p in parts: d=D*len(p)/L; cues.append((t0,t0+d,p)); t0+=d
def ts(x,sep): h=int(x//3600); m=int(x%3600//60); s=x%60; return f'{h:02}:{m:02}:{int(s):02}{sep}{int(round((s%1)*1000)) if sep==',' else int((s%1)*100):0{3 if sep==',' else 2}}'
with open('captions.srt','w',encoding='utf-8') as f:
    for i,(a,b,p) in enumerate(cues,1): f.write(f'{i}\n{ts(a,",")} --> {ts(b,",")}\n{p}\n\n')
with open('captions.ass','w',encoding='utf-8') as f:
    f.write('[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n')
    f.write('Style: D,Arial,34,&H00FFFFFF,&H00000000,&H99000000,0,0,3,10,0,2,200,200,60\n\n[Events]\nFormat: Layer, Start, End, Style, Text\n')
    for a,b,p in cues: f.write(f'Dialogue: 0,{ts(a,".")},{ts(b,".")},D,{p}\n')
fc.append(f'{prev}ass=captions.ass[vout]')
run(['ffmpeg','-y',*ins,'-filter_complex',';'.join(fc),'-map','[vout]','-map','[aud]','-c:v','libx264','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart','one-cent-demo.mp4'])
print('total',total, P)
