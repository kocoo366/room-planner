# 12/26 landing illustration (original isometric drawing, no assets): writes web/src/assets/landing-room.svg
# python scripts/landing_art.py
import math
W,H=560,440; S=58; CX,CY=280,150
c30,s30=math.cos(math.radians(30)),math.sin(math.radians(30))
def P(x,y,z): return (CX+(x-z)*c30*S, CY+(x+z)*s30*S-y*S)
def pts(*ps): return ' '.join(f'{a:.1f},{b:.1f}' for a,b in (P(*p) for p in ps))
RX,RZ,RH=4.2,3.6,2.1
o=[]
o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="360 카메라로 찍은 방과 가구 배치 그림">')
o.append('<defs><linearGradient id="fl" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#22324a"/><stop offset="1" stop-color="#16202e"/></linearGradient>'
         '<linearGradient id="wl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a3b55" stop-opacity=".55"/><stop offset="1" stop-color="#1d2a3d" stop-opacity=".9"/></linearGradient>'
         f'<clipPath id="floor"><polygon points="{pts((0,0,0),(RX,0,0),(RX,0,RZ),(0,0,RZ))}"/></clipPath>'
         '<radialGradient id="glow" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#0a84ff" stop-opacity=".35"/><stop offset="1" stop-color="#0a84ff" stop-opacity="0"/></radialGradient></defs>')
# back walls (left: x=0 plane, right: z=0 plane)
o.append(f'<polygon points="{pts((0,0,0),(0,0,RZ),(0,RH,RZ),(0,RH,0))}" fill="url(#wl)" stroke="#3b5270" stroke-width="1.2"/>')
o.append(f'<polygon points="{pts((0,0,0),(RX,0,0),(RX,RH,0),(0,RH,0))}" fill="url(#wl)" stroke="#3b5270" stroke-width="1.2"/>')
# window on right wall, door on left wall
o.append(f'<polygon points="{pts((2.4,0.9,0),(3.7,0.9,0),(3.7,1.75,0),(2.4,1.75,0))}" fill="#5ac8fa" fill-opacity=".22" stroke="#5ac8fa" stroke-opacity=".7"/>')
o.append(f'<polygon points="{pts((0,0,2.3),(0,0,3.2),(0,1.85,3.2),(0,1.85,2.3))}" fill="#ff9f0a" fill-opacity=".18" stroke="#ff9f0a" stroke-opacity=".75"/>')
# floor + grid
o.append(f'<polygon points="{pts((0,0,0),(RX,0,0),(RX,0,RZ),(0,0,RZ))}" fill="url(#fl)" stroke="#4a6587" stroke-width="1.4"/>')
for i in range(1,7):
    x=RX*i/7; a,b=P(x,0,0),P(x,0,RZ); o.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#ffffff" stroke-opacity=".05"/>')
for i in range(1,6):
    z=RZ*i/6; a,b=P(0,0,z),P(RX,0,z); o.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#ffffff" stroke-opacity=".05"/>')
def box(x0,z0,w,d,h,top,side1,side2,y0=0,op=1):
    x1,z1=x0+w,z0+d
    o.append(f'<g opacity="{op}"><polygon points="{pts((x1,y0,z0),(x1,y0,z1),(x1,y0+h,z1),(x1,y0+h,z0))}" fill="{side1}"/>'
             f'<polygon points="{pts((x0,y0,z1),(x1,y0,z1),(x1,y0+h,z1),(x0,y0+h,z1))}" fill="{side2}"/>'
             f'<polygon points="{pts((x0,y0+h,z0),(x1,y0+h,z0),(x1,y0+h,z1),(x0,y0+h,z1))}" fill="{top}"/></g>')
# shadows
def shadow(x0,z0,w,d):
    o.append(f'<polygon points="{pts((x0-.08,0,z0-.08),(x0+w+.08,0,z0-.08),(x0+w+.08,0,z0+d+.08),(x0-.08,0,z0+d+.08))}" fill="#000" fill-opacity=".28"/>')
# chairs behind table (z smaller) first, table, chairs in front
tx,tz,tw,td=1.0,1.35,2.2,0.95
chairs_back=[(1.2+i*0.7,0.75) for i in range(3)]
chairs_front=[(1.2+i*0.7,2.45) for i in range(3)]
for x,z in chairs_back:
    shadow(x,z,.45,.45); box(x,z,.45,.45,.45,'#8e9bb0','#5b677a','#6e7b8f'); box(x,z,.45,.08,.9,'#a5b1c4','#5b677a','#76839a')
shadow(tx,tz,tw,td)
box(tx+.1,tz+.1,.08,.08,.72,'#c9d3e3','#7f8ba0','#97a3b8'); box(tx+tw-.18,tz+td-.18,.08,.08,.72,'#c9d3e3','#7f8ba0','#97a3b8')
box(tx,tz,tw,td,.06,'#e9eef6','#9aa6ba','#b8c3d4',y0=.72)
for x,z in chairs_front:
    shadow(x,z,.45,.45); box(x,z,.45,.45,.45,'#8e9bb0','#5b677a','#6e7b8f'); box(x,z+.37,.45,.08,.9,'#a5b1c4','#5b677a','#76839a')
# 360 camera on tripod (right of the table)
cx,cz=3.6,3.0
g=P(cx,0,cz); top=P(cx,1.4,cz)
o.append('<g clip-path="url(#floor)">'); o.append(f'<ellipse cx="{g[0]:.1f}" cy="{g[1]:.1f}" rx="70" ry="38" fill="url(#glow)"/>')
for r,op in ((0.55,.55),(0.95,.35),(1.35,.2)):
    ring=' '.join(f'{a:.1f},{b:.1f}' for a,b in (P(cx+r*math.cos(t/40*2*math.pi),0.01,cz+r*math.sin(t/40*2*math.pi)) for t in range(41)))
    o.append(f'<polyline points="{ring}" fill="none" stroke="#0a84ff" stroke-opacity="{op}" stroke-width="1.6" stroke-dasharray="5 5"/>')
o.append('</g>')
for dx,dz in ((.28,0),(-.16,.24),(-.14,-.24)):
    f=P(cx+dx,0,cz+dz); o.append(f'<line x1="{f[0]:.1f}" y1="{f[1]:.1f}" x2="{top[0]:.1f}" y2="{top[1]+12:.1f}" stroke="#c7ced9" stroke-width="2"/>')
o.append(f'<line x1="{top[0]:.1f}" y1="{top[1]+12:.1f}" x2="{top[0]:.1f}" y2="{top[1]-2:.1f}" stroke="#c7ced9" stroke-width="3"/>')
o.append(f'<rect x="{top[0]-7:.1f}" y="{top[1]-26:.1f}" width="14" height="26" rx="5" fill="#2c2c2e" stroke="#e5e5ea" stroke-width="1.5"/>')
o.append(f'<circle cx="{top[0]:.1f}" cy="{top[1]-18:.1f}" r="4.5" fill="#0a84ff"/><circle cx="{top[0]:.1f}" cy="{top[1]-18:.1f}" r="1.8" fill="#bfe0ff"/>')
# dimension labels
def label(p,text,dx=0,dy=0):
    x,y=p; w=len(text)*7.4+18
    o.append(f'<g transform="translate({x+dx:.1f},{y+dy:.1f})"><rect x="{-w/2:.1f}" y="-12" width="{w:.1f}" height="24" rx="12" fill="#1c1c1e" fill-opacity=".92" stroke="#3a3a3c"/>'
             f'<text x="0" y="4.5" text-anchor="middle" font-family="-apple-system,Segoe UI,Malgun Gothic,sans-serif" font-size="13" font-weight="600" fill="#f2f2f7">{text}</text></g>')
a,b=P(0,0,RZ+.35),P(RX,0,RZ+.35); o.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#8e8e93" stroke-width="1.2"/>')
label(P(RX/2,0,RZ+.35),'4.20 m',0,14)
a,b=P(RX+.35,0,0),P(RX+.35,0,RZ); o.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#8e8e93" stroke-width="1.2"/>')
label(P(RX+.35,0,RZ/2),'3.56 m',18,10)
a,b=P(0,0,RZ+.2),P(0,RH,RZ+.2); o.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#8e8e93" stroke-width="1.2"/>')
label(P(0,RH/2,RZ+.2),'천장 2.75 m',-44,0)
o.append('</svg>')
open(r'C:/dev/room-planner/web/src/assets/landing-room.svg','w',encoding='utf-8').write('\n'.join(o))
