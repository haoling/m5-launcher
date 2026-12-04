# サンプルアプリのアイコン（128x128 PNG）を作り直すスクリプト。リポジトリのルートで実行する。
import math, sys
from PIL import Image, ImageDraw
S=4; N=128*S
def base(color):
    im=Image.new("RGB",(N,N),(16,20,24)); d=ImageDraw.Draw(im)
    d.rectangle([0,0,N-1,N-1],fill=color); return im,d
def save(im,p): im.resize((128,128),Image.LANCZOS).save(p,optimize=True)
W=(255,255,255)
# sync: two arcs with arrowheads
im,d=base((45,156,219)); c=N//2; r=36*S; w=11*S
d.arc([c-r,c-r,c+r,c+r],200,340,fill=W,width=w); d.arc([c-r,c-r,c+r,c+r],20,160,fill=W,width=w)
for ang in (340,160):
    a=math.radians(ang); x=c+r*math.cos(a); y=c+r*math.sin(a)
    t=math.radians(ang+90); k=16*S
    pts=[(x+k*math.cos(t),y+k*math.sin(t)),(x+k*math.cos(t+2.3),y+k*math.sin(t+2.3)),(x+k*math.cos(t-2.3),y+k*math.sin(t-2.3))]
    d.polygon(pts,fill=W)
save(im,"apps/sync/icon.png")
# hello: smile
im,d=base((242,153,74)); r=40*S
d.ellipse([c-r,c-r,c+r,c+r],outline=W,width=9*S)
for dx in (-15,15): d.ellipse([c+dx*S-6*S,c-14*S-6*S,c+dx*S+6*S,c-14*S+6*S],fill=W)
d.arc([c-22*S,c-16*S,c+22*S,c+24*S],20,160,fill=W,width=8*S)
save(im,"apps/hello/icon.png")
# sysinfo: "i"
im,d=base((111,207,151)); r=40*S
d.ellipse([c-r,c-r,c+r,c+r],outline=W,width=9*S)
d.ellipse([c-7*S,c-28*S,c+7*S,c-14*S],fill=W)
d.rounded_rectangle([c-6*S,c-6*S,c+6*S,c+26*S],radius=4*S,fill=W)
save(im,"apps/sysinfo/icon.png")
# wifiscan: Wi-Fi の扇形
im,d=base((86,204,242)); cy=c+30*S
for r in (60,42,24):
    rr=r*S; d.arc([c-rr,cy-rr,c+rr,cy+rr],225,315,fill=W,width=11*S)
d.ellipse([c-8*S,cy-8*S,c+8*S,cy+8*S],fill=W)
save(im,"apps/wifiscan/icon.png")
# fileserver: フォルダと上下の矢印
im,d=base((155,89,182))
d.rounded_rectangle([c-44*S,c-34*S,c-8*S,c-18*S],radius=5*S,fill=W)
d.rounded_rectangle([c-44*S,c-26*S,c+44*S,c+38*S],radius=7*S,fill=W)
P=(155,89,182)
for x,up in ((c-14*S,True),(c+14*S,False)):
    y0,y1=c-14*S,c+28*S
    d.rectangle([x-4*S,y0+(10*S if up else 0),x+4*S,y1-(0 if up else 10*S)],fill=P)
    tip,bs=(y0,y0+14*S) if up else (y1,y1-14*S)
    d.polygon([(x,tip),(x-11*S,bs),(x+11*S,bs)],fill=P)
save(im,"apps/fileserver/icon.png")
# reader: 開いた本
im,d=base((235,87,87)); P=(235,87,87)
d.polygon([(c,c-26*S),(c-46*S,c-36*S),(c-46*S,c+30*S),(c,c+40*S)],fill=W)
d.polygon([(c,c-26*S),(c+46*S,c-36*S),(c+46*S,c+30*S),(c,c+40*S)],fill=W)
d.line([(c,c-26*S),(c,c+40*S)],fill=P,width=4*S)
for k in range(3):
    y=c-14*S+k*14*S
    d.line([(c-36*S,y-4*S),(c-10*S,y+2*S)],fill=P,width=3*S)
    d.line([(c+10*S,y+2*S),(c+36*S,y-4*S)],fill=P,width=3*S)
save(im,"apps/reader/icon.png")
# inbox: トレイと、上から入る矢印
im,d=base((242,201,76)); P=(242,201,76)
d.rounded_rectangle([c-46*S,c+2*S,c+46*S,c+44*S],radius=8*S,fill=W)
d.rounded_rectangle([c-36*S,c+2*S,c+36*S,c+20*S],radius=4*S,fill=P)
d.polygon([(c-46*S,c+8*S),(c-36*S,c+8*S),(c-36*S,c+2*S)],fill=W)
d.rectangle([c-8*S,c-50*S,c+8*S,c-12*S],fill=W)
d.polygon([(c,c+14*S),(c-24*S,c-14*S),(c+24*S,c-14*S)],fill=W)
save(im,"apps/inbox/icon.png")
# clock: 文字盤と、扇形の分針
im,d=base((52,73,94)); P=(52,73,94); r=48*S
d.ellipse([c-r,c-r,c+r,c+r],fill=W)
for k in range(12):
    a=math.radians(k*30); r0=(40 if k%3 else 36)*S
    d.line([(c+r0*math.sin(a),c-r0*math.cos(a)),(c+44*S*math.sin(a),c-44*S*math.cos(a))],fill=P,width=(4 if k%3 else 6)*S)
d.pieslice([c-34*S,c-34*S,c+34*S,c+34*S],-90+60,-90+90,fill=(170,170,170),outline=P,width=3*S)
d.pieslice([c-20*S,c-20*S,c+20*S,c+20*S],-90+58,-90+92,fill=W)
for ang in (60,90):
    a=math.radians(ang); d.line([(c,c),(c+20*S*math.sin(a),c-20*S*math.cos(a))],fill=P,width=3*S)
a=math.radians(300+15)
d.polygon([(c+24*S*math.sin(a),c-24*S*math.cos(a)),(c+5*S*math.cos(a),c+5*S*math.sin(a)),(c-6*S*math.sin(a),c+6*S*math.cos(a)),(c-5*S*math.cos(a),c-5*S*math.sin(a))],fill=P)
d.ellipse([c-5*S,c-5*S,c+5*S,c+5*S],fill=P)
save(im,"apps/clock/icon.png")
# mines: 地雷（丸ととげ）と、右上の旗
im,d=base((96,110,124)); P=(96,110,124); B=(24,24,24); R=(224,48,48)
mx,my=c-8*S,c+10*S; r=28*S
for k in range(8):
    a=math.radians(k*45); d.line([(mx,my),(mx+44*S*math.cos(a),my+44*S*math.sin(a))],fill=B,width=9*S)
d.ellipse([mx-r,my-r,mx+r,my+r],fill=B)
d.ellipse([mx-16*S,my-16*S,mx-4*S,my-4*S],fill=W)
fx,fy=c+30*S,c-50*S
d.rectangle([fx,fy,fx+5*S,fy+40*S],fill=W)
d.polygon([(fx,fy),(fx,fy+22*S),(fx-26*S,fy+11*S)],fill=R)
d.rectangle([fx-12*S,fy+38*S,fx+17*S,fy+44*S],fill=W)
save(im,"apps/mines/icon.png")
# blackjack: 緑の卓に、少し傾けて重ねた 2 枚のカード（A と、ハートの 10 の札）
im,d=base((14,110,64)); B=(24,24,24); R=(208,24,24)
def card(cx,cy,ang,draw_face):
    w,h=52*S,74*S; layer=Image.new("RGBA",(N,N),(0,0,0,0)); ld=ImageDraw.Draw(layer)
    x0,y0=N//2-w//2,N//2-h//2
    ld.rounded_rectangle([x0,y0,x0+w,y0+h],radius=7*S,fill=W,outline=(60,60,60),width=2*S)
    draw_face(ld,x0,y0,w,h)
    layer=layer.rotate(ang,resample=Image.BICUBIC,center=(N//2,N//2),translate=(cx-N//2,cy-N//2))
    im.paste(layer,(0,0),layer)
def heart(ld,cx,cy,s,col):
    r=s*26//100; oy=cy-s//2+r
    ld.ellipse([cx-2*r+S,oy-r,cx+S,oy+r],fill=col); ld.ellipse([cx-S,oy-r,cx+2*r-S,oy+r],fill=col)
    ld.polygon([(cx-2*r+S,oy+r//3),(cx+2*r-S,oy+r//3),(cx,cy+s//2)],fill=col)
def spade(ld,cx,cy,s,col):
    r=s*26//100; h=s//2; oy=cy+h-2*r
    ld.polygon([(cx,cy),(cx-s//6,cy+h),(cx+s//6,cy+h)],fill=col)
    ld.ellipse([cx-2*r+S,oy-r,cx+S,oy+r],fill=col); ld.ellipse([cx-S,oy-r,cx+2*r-S,oy+r],fill=col)
    ld.polygon([(cx-2*r+S,oy-r//3),(cx+2*r-S,oy-r//3),(cx,cy-h)],fill=col)
card(c-14*S,c+2*S,12,lambda ld,x,y,w,h:heart(ld,x+w//2,y+h//2,30*S,R))
card(c+14*S,c-2*S,-10,lambda ld,x,y,w,h:spade(ld,x+w//2,y+h//2,34*S,B))
save(im,"apps/blackjack/icon.png")
# gbgps: 位置のピンと地面の輪
im,d=base((39,174,96)); px,py=c,c+4*S; r=26*S
d.ellipse([px-r,py-30*S-r,px+r,py-30*S+r],fill=W)
d.polygon([(px-23*S,py-17*S),(px+23*S,py-17*S),(px,py+34*S)],fill=W)
d.ellipse([px-10*S,py-40*S,px+10*S,py-20*S],fill=(39,174,96))
d.ellipse([px-36*S,py+28*S,px+36*S,py+46*S],outline=W,width=6*S)
save(im,"apps/gbgps/icon.png")
# gbnav: 右に曲がる矢印
im,d=base((41,128,185)); w=15*S
d.line([(c-18*S,c+44*S),(c-18*S,c-2*S)],fill=W,width=w)
d.ellipse([c-18*S-w//2,c-2*S-w//2,c-18*S+w//2,c-2*S+w//2],fill=W)
d.ellipse([c-18*S-w//2,c+44*S-w//2,c-18*S+w//2,c+44*S+w//2],fill=W)
d.line([(c-18*S,c-2*S),(c+14*S,c-2*S)],fill=W,width=w)
d.polygon([(c+44*S,c-2*S),(c+10*S,c-30*S),(c+10*S,c+26*S)],fill=W)
save(im,"apps/gbnav/icon.png")
