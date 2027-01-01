"""Calculate relative trajectories from individual spoken takes. No model fitting."""
import sys,hashlib,json
from pathlib import Path
import numpy as np
import parselmouth as pm

def track(p):
    sound=pm.Sound(str(p)).convert_to_mono().resample(16000)
    if sound.duration>30 or sound.duration<.35:raise ValueError('Please choose a spoken passage between 0.35s and 30s.')
    x=sound.values[0]; f=sound.to_pitch_ac(time_step=.01,pitch_floor=80,pitch_ceiling=480)
    vv=f.selected_array['frequency'];sec=f.xs()
    db=np.array([10*np.log10(1e-12+np.mean(x[max(0,i-320):i+320]**2)) for i in np.round(sec*16000).astype(int)])
    valid=(vv>0)&(db>db.max()-31)
    if valid.sum()<10:raise ValueError('Too little voiced audio')
    st=12*np.log2(vv[valid]); t=sec[valid]; mid=np.median(st)
    st=np.clip(st-mid,-7,7)
    width=t[-1]-t[0]
    knots=np.linspace(t[0],t[-1],65)
    def smooth(q,v,sd):
        wt=np.exp(-.5*((knots[:,None]-q[None,:])/sd)**2)
        return (wt@v)/(wt.sum(axis=1)+1e-10)
    pitch=smooth(t,st,max(.043,.033*width))
    margin=np.percentile(db[valid],70)
    level=smooth(sec,np.clip(db-margin,-14,6),max(.05,.04*width))
    # Positive timing control marks a sustained voiced nucleus, negative an onset.
    # Voicing in a local window distinguishes an intervening gap from a held vowel.
    timing=smooth(sec,valid.astype(float),max(.05,.06*width))
    def centre(v,bound):return np.round(np.clip(v-v.mean(),-bound,bound),5).tolist()
    return dict(file=p.name,sha256=hashlib.sha256(p.read_bytes()).hexdigest(),span=round(width,4),
        pitch=centre(pitch,5.5),energy=centre(level,6),sustain=centre(timing,.6))
if __name__=='__main__':
    path=Path(sys.argv[1])
    if path.is_file():
        item=track(path)
        with Path(sys.argv[2]).open('xb') as f:
            for key in ('pitch','energy','sustain'):f.write(np.array(item[key],dtype='<f4').tobytes())
    else:
        names=['NEU','HAP','SAD','ANG','FEA','DIS']
        data=[track(path/('1064_ITS_'+k+'_XX.wav')) for k in names]
        Path('src/takes.json').write_text(json.dumps(dict(zip(names,data)),indent=1)+'\n')
