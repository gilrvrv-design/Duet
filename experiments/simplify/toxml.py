"""A two-hand MIDI file's first bars as MusicXML (one piano part, right hand staff 1, left staff 2)."""
import sys, mido
from collections import defaultdict
src,out,title,bars,fifths=sys.argv[1],sys.argv[2],sys.argv[3],int(sys.argv[4]),int(sys.argv[5])
DIV=8; TYPES=[(32,'whole',0),(24,'half',1),(16,'half',0),(12,'quarter',1),(8,'quarter',0),(6,'eighth',1),(4,'eighth',0),(3,'16th',1),(2,'16th',0),(1,'32nd',0)]
SH=['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
m=mido.MidiFile(src); tpb=m.ticks_per_beat; sig=None; tempo=None; hands={}
for t in m.tracks:
    now=0; on=defaultdict(list); notes=[]
    for x in t:
        now+=x.time
        if x.type=='time_signature' and not sig: sig=(x.numerator,x.denominator)
        if x.type=='set_tempo' and not tempo: tempo=x.tempo
        if x.type=='note_on' and x.velocity: on[x.note].append(now)
        elif x.type in('note_on','note_off') and on[x.note]:
            s=on[x.note].pop(0); a=round(s/tpb*DIV); b=max(a+1,round(now/tpb*DIV)); notes.append((a,b,x.note))
    if notes: hands[len(hands)+1]=notes
BAR=DIV*4*sig[0]//sig[1]
def groups(notes):
    g=defaultdict(set)
    for a,b,p in notes:
        if a<BAR*bars: g[a].add((min(b,BAR*bars),p))
    out=defaultdict(set)   # (start,end) -> pitches
    for a,s in g.items():
        for b,p in s: out[a,b].add(p)
    return sorted(out.items(),key=lambda k:(k[0][0],-max(k[1])))
def voices(gs):
    vs=[]
    for (a,b),ps in gs:
        for v in vs:
            if v[-1][1]<=a: v.append((a,b,ps)); break
        else: vs.append([(a,b,ps)])
    return vs
def split(a,b):
    while a<b:
        end=min(b,(a//BAR+1)*BAR); d=next(t for t in TYPES if t[0]<=end-a); yield a,d; a+=d[0]
def note(p,d,voice,staff,chord=False,start=False,stop=False):
    s='<note>'+('<chord/>' if chord else '')
    if p is None: s+='<rest/>'
    else:
        n=SH[p%12]; s+=f'<pitch><step>{n[0]}</step>'+('<alter>1</alter>' if '#' in n else '')+f'<octave>{p//12-1}</octave></pitch>'
    s+=f'<duration>{d[0]}</duration>'+('<tie type="stop"/>' if stop else '')+('<tie type="start"/>' if start else '')
    s+=f'<voice>{voice}</voice><type>{d[1]}</type>'+('<dot/>' if d[2] else '')+f'<staff>{staff}</staff>'
    if start or stop: s+='<notations>'+('<tied type="stop"/>' if stop else '')+('<tied type="start"/>' if start else '')+'</notations>'
    return s+'</note>'
meas=[[] for _ in range(bars)]
for staff,notes in hands.items():
    for k,v in enumerate(voices(groups(notes))):
        voice=(staff-1)*4+k+1; body=[[] for _ in range(bars)]; at=0
        for a,b,ps in v+[(BAR*bars,BAR*bars,None)]:
            for s,d in split(at,a): body[s//BAR].append(note(None,d,voice,staff))
            if ps:
                parts=list(split(a,b))
                for i,(s,d) in enumerate(parts):
                    for j,p in enumerate(sorted(ps)): body[s//BAR].append(note(p,d,voice,staff,j>0,i<len(parts)-1,i>0))
            at=max(at,b)
        for i in range(bars): meas[i].append(''.join(body[i]))
bpm=60e6/(tempo or 500000)
x=['<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',f'<score-partwise version="4.0"><work><work-title>{title}</work-title></work><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1">']
for i,vs in enumerate(meas):
    x.append(f'<measure number="{i+1}">')
    if i==0: x.append(f'<attributes><divisions>{DIV}</divisions><key><fifths>{fifths}</fifths></key><time><beats>{sig[0]}</beats><beat-type>{sig[1]}</beat-type></time><staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef><clef number="2"><sign>F</sign><line>4</line></clef></attributes><direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>{bpm:.0f}</per-minute></metronome></direction-type><sound tempo="{bpm:.0f}"/></direction>')
    x.append(f'<backup><duration>{BAR}</duration></backup>'.join(vs)); x.append('</measure>')
open(out,'w').write('\n'.join(x)+'</part></score-partwise>')
