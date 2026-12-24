"""What a simplifier keeps of a piece's opening, and how hard it is (README.md): needs music21."""
from pathlib import Path
import sys,os,json,mido
from collections import defaultdict
from duet.songwriter.midi_io import piano_midi_file
from duet.music.song import Song
from duet.music.timing import beat_index
from duet.music.track import TrackNote, events
from duet.orchestrator.difficulty import pianist_stats,pianist_difficulty
HERE=Path(__file__).parent; ORIGINALS=HERE.parents[1]/'examples'/'originals'
P={'the-entertainer':(20,(2,4)),'fur-elise':(24,(3,8))}
def tracks(f):
    m=mido.MidiFile(f); out=[]
    for t in m.tracks:
        now=0;on=defaultdict(list);n=[]
        for x in t:
            now+=x.time
            if x.type=='note_on' and x.velocity: on[x.note].append(now)
            elif x.type in('note_on','note_off') and on[x.note]: s=on[x.note].pop(0); n.append((s/m.ticks_per_beat,(now-s)/m.ticks_per_beat,x.note))
        if n: out.append(n)
    return out,next((x.tempo for t in m.tracks for x in t if x.type=='set_tempo'),500000)
def xml(f):   # hands from the staves; ties joined
    import music21
    s=music21.converter.parse(f).stripTies(); H=[]
    for p in s.parts:
        n=[(float(x.offset),float(x.quarterLength),q.midi) for x in p.flatten().notes for q in x.pitches]; H.append(sorted(n))
    return H
def jump(h):
    on=defaultdict(list)
    for s,d,p in h: on[round(s*24)].append(p)
    c=[sum(v)/len(v) for _,v in sorted(on.items())]; j=sorted(abs(a-b) for a,b in zip(c,c[1:])); return max(j),sum(j)/len(j)
def near(a,b): return sum(any(abs(x[0]-y[0])<.13 and x[2]%12==y[2]%12 for y in b) for x in a)
if __name__=='__main__':
  for f,(bars,sig) in P.items():
    end=bars*sig[0]*4/sig[1]; orig,tempo=tracks(str(ORIGINALS/f'{f}.mid')); O=[[n for n in h if n[0]<end-.01] for h in orig]
    tune=[(beat_index(e.bar,e.beat,sig[0])*4/sig[1],e.dur*4/sig[1],e.pitch) for e in piano_midi_file(str(ORIGINALS/f'{f}.mid'),split='tune')[0].events]; tune=[n for n in tune if n[0]<end-.01]
    V={'original':O}
    for L in(1,2,4):
        ev=piano_midi_file(str(ORIGINALS/f'{f}.mid'),level=L)[0].events
        n=[(beat_index(e.bar,e.beat,sig[0])*4/sig[1],e.dur*4/sig[1],e.pitch) for e in ev]; n=[x for x in n if x[0]<end-.01]; T=set(tune); V[f'ours {L}']=[[x for x in n if x in T],[x for x in n if x not in T]]
    for L in('L1','L2'):
        x=str(HERE/f'{f}-{L}.musicxml')
        if os.path.exists(x): V[f'skill {L}']=xml(x)
    print('\n'+f,bars,'bars; tune',len(tune)); print(f'{"":11} tune%  tune-octave-exact%  RH notes  LH notes  LH of original%  LH chords max  LH jump max/mean  RH max at once  RH fastest onsets/s  our level')
    q=tempo/1e6
    for k,(R,Lh) in V.items():
        on=sorted({round(s*24)/24 for s,_,_ in R}); fast=max(sum(a<=o<a+1/q for o in on) for a in on)
        cnt=lambda h:max(sum(abs(a[0]-b[0])<.01 for b in h) for a in h)
        song=Song.model_validate({'meta':{'time_signature':sig,'tempo_bpm':60/q*sig[1]/4,'title':'x'},'parts':{'pianist':{'instrument':'piano-88','performer':'human'}},'events':events('pianist',[TrackNote(round(s*sig[1]/4,4),max(.02,round(d*sig[1]/4,4)),p,80) for s,d,p in sorted(R+Lh)],sig[0])})
        ex=sum(any(abs(t[0]-y[0])<.13 and t[2]==y[2] for y in R+Lh) for t in tune)
        jm=jump(Lh); print(f'{k:11} {near(tune,R+Lh)/len(tune):5.0%} {ex/len(tune):10.0%} {len(R):14} {len(Lh):9} {near(Lh,O[1])/len(Lh):12.0%} {cnt(Lh):13} {jm[0]:12.0f}/{jm[1]:.1f} {cnt(R):12} {fast:14} {pianist_difficulty(song,part="pianist"):14}')
