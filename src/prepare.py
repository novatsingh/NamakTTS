"""Adapt the pinned Atlas frontend/renderer, linking NAMAK's generated tensor code."""
from pathlib import Path
import shutil,sys
up=Path('atlas/engine')
d=Path('generated')
shutil.copytree(up,d,dirs_exist_ok=True)
cpu=d/'cpu'
def write(path,s):
 path.write_text('// NamakTTS 0.8 modifications. See NOTICE and LICENSE.\n'+s)
p=cpu/'product.blood'
s=p.read_text().replace('out_step: u64) = "voca_mul32"','out_step: u64, relu: u64) = "voca_mul32"')
i=s.index('fn times(rows:')
orig=s[i:s.index(' needs',i)]
inner=orig.replace('times(','times_inner(')[:-1]+', relu: u64)'
s=s[:i]+orig+''' needs { Blas, Matrix } {
    times_inner(rows, by, a, a_step, mut out, out_step, 0)
}

'''+inner+s[i+len(orig):]
s=s.replace('    let (n, k) = (by.n, by.k)','    if rows == 0 { return }\n    let (n, k) = (by.n, by.k)').replace('by.b, mut out, out_step)','by.b, mut out, out_step, relu)')
write(p,s)
p=cpu/'student.blood'
s=p.read_text().replace('times(rows, by.up, s.t, c, mut s.wide, wide)\n        relu_all(mut s.wide[0..rows * wide])','times_inner(rows, by.up, s.t, c, mut s.wide, wide, 1)')
write(p,s)
p=cpu/'model.blood'
s=p.read_text();i=s.index('fn Linear.packed');j=s.index('\n}',i)
s=s[:i]+s[i:j].replace('23','31').replace('24','32')+s[j:]
write(p,s)
p=cpu/'x86.c'
s=p.read_text()
i=s.index('// out = a * w + bias for `m`');j=s.index('// A 64-bit number',i)
s=s[:i]+Path('voice.h').read_text()+'\n'+s[j:]
# Fixed FFT lengths let the compiler remove run and last-stage tests.
s=s.replace('static void four(', 'static inline __attribute__((always_inline)) void four(')
i=s.index('    int run = 1;',s.index('static void stages('));j=s.index('    for (int q = 0; q < half;',i)
s=s[:i]+'''    // The voice loads exactly 128- and 256-point complex plans.
    four(p,1,xr,xi,p->re[to],p->im[to]);
    four(p,4,p->re[to],p->im[to],p->re[to^1],p->im[to^1]);
    four(p,16,p->re[to^1],p->im[to^1],p->re[to],p->im[to]);
    xr=p->re[to];xi=p->im[to];
    if(m==256){four(p,64,xr,xi,out_re,out_im);return;}
    if(m!=128)abort();
'''+s[j:]
write(p,s)
# Private bulk output preserves the normal streaming protocol if no FD was passed.
p=cpu/'product.blood'
write(p,p.read_text().replace('pub shareable extern service Matrix {','''pub shareable extern service Matrix {
    fn bulk() -> u64 = "namaktts_setup"
    fn put(@ptr sound: [f32], n: u64) = "namaktts_put"
    fn finish() = "namaktts_end"'''))
p=cpu/'package.blood'
p.write_text(p.read_text().replace('"voca_narrow"', '"voca_narrow", "namaktts_setup", "namaktts_put", "namaktts_end"'))
p=d/'live/main.blood'
s=p.read_text().replace('let out: Vec<u8>', 'let bulk = voca.Matrix.bulk() == 1\n    let out: Vec<u8>')
s=s.replace('                send(v.sound.wave[voca.FRONT + sent..voca.FRONT + ready], mut out)?','''                if bulk { voca.Matrix.put(v.sound.wave[voca.FRONT + sent..voca.FRONT + ready], ready - sent) }
                else { send(v.sound.wave[voca.FRONT + sent..voca.FRONT + ready], mut out)? }''')
s=s.replace('std.sys.Stdio.write_out([0u8; 4])?', 'if bulk { voca.Matrix.finish() } else { std.sys.Stdio.write_out([0u8; 4])? }')
write(p,s)
p=cpu/'x86.c'
p.write_text(p.read_text()+'\n'+Path('src/bulk.c').read_text())
sys.path.insert(0,str(Path('namak').resolve()))
from tensor.voicefft import widen
p.write_text(widen(p.read_text()))
p=d/'live/main.blood'
p.write_text(p.read_text().replace('voice, i == 0)','voice, i == 0 && !bulk)').replace('if i == 0 { voca.PIECE } else { stride }','if bulk { 1 << 32 } else { if i == 0 { voca.PIECE } else { stride } }'))
p=cpu/'x86.c'
s=p.read_text().replace('AVX2 void cblas_sgemm(', 'static int namak_blas3(int,int,int,int,const float*,int,const float*,int,float*,int,int);\nAVX2 void cblas_sgemm(')
s=s.replace('if (order != 101 || turn_a != 111) abort();','''if (order != 101 || turn_a != 111) abort();
    if(alpha==1 && (beta==0 || beta==1) && namak_blas3(turn_b,m,n,k,a,lda,b,ldb,c,ldc,beta==1))return;''')
p.write_text(s)
p=cpu/'fft.blood'
write(p,p.read_text().replace('extern service Dsp {','''extern service Dsp {
    fn root(n: u64, share: f32, @ptr re: [f32], @ptr im: [f32], @ptr mut sizes: [f32], @ptr mut cos: [f32], @ptr mut sin: [f32]) -> u64 = "namaktts_root"'''))
p=cpu/'package.blood'
p.write_text(p.read_text().replace('"namaktts_end"', '"namaktts_end", "namaktts_root"'))
p=cpu/'sound.blood'
write(p,p.read_text().replace('    rooted(at.re,', '''    if Dsp.root(fft.m + 4, share, at.re, at.im, mut to.size, mut to.cos, mut to.sin) == 1 { return }
    rooted(at.re,'''))
from tensor.dsp3 import real
p=cpu/'x86.c'
p.write_text(real(p.read_text())+'\n'+Path('namak/tensor/overlap.h.in').read_text())
p=cpu/'fft.blood'
s=p.read_text().replace('extern service Dsp {','''extern service Dsp {
    fn noise3(plan: Plan, level: f32, @ptr sz: [f32], @ptr cs: [f32], @ptr sn: [f32], @ptr hiss: [f32], @ptr be: [f32], @ptr bo: [f32], @ptr mut wave: [f32]) -> u64 = "namaktts_noise3"
    fn join3(plan: Plan, @ptr re: [f32], @ptr mut im: [f32], @ptr be: [f32], @ptr bo: [f32], @ptr mut wave: [f32]) -> u64 = "namaktts_join3"''')
i=s.index('    Dsp.run(f.inverse',s.index('fn Fft.overlap'))
p.write_text(s[:i]+'''    if Dsp.join3(f.inverse, re, mut im, f.back_even, f.back_odd, mut wave) == 1 { return }
'''+s[i:])
p=cpu/'package.blood'
p.write_text(p.read_text().replace('"namaktts_root"','"namaktts_root", "namaktts_join3", "namaktts_noise3"'))
p=cpu/'sound.blood'
s=p.read_text()
a=s.index('        within(s.soft, f.noise')
b=s.index('        s.noise += 1',a)
lines=s[a:b].splitlines()
s=s[:a]+'\n'.join(lines[1:3])+'''
        let fast = j >= 4 * s.first + 3 && Dsp.noise3(s.small.inverse, f.noise[frame * wide + NOISE + sub % 4].exp(), s.soft.size, s.soft.cos, s.soft.sin, s.hiss[window..window + 264], s.small.back_even, s.small.back_odd, mut s.wave[at..at + 256]) == 1
        if !fast {
'''+'\n'.join('    '+x for x in (lines[:1]+lines[3:]))+'\n        }\n'+s[b:]
p.write_text(s)
p=cpu/'x86.c'
p.write_text(p.read_text()+'\n'+Path('namak/tensor/osc3.h.in').read_text())
p=cpu/'fft.blood'
p.write_text(p.read_text().replace('extern service Dsp {','''extern service Dsp {
    fn source3(pitch: f64, glide: f64, phase: f64, @ptr mut out: [f32]) -> f64 = "namaktts_source3"'''))
p=cpu/'package.blood'
p.write_text(p.read_text().replace('"namaktts_root"', '"namaktts_root", "namaktts_source3"'))
p=cpu/'sound.blood'
s=p.read_text()
ix=s.index('fn Sound.draw(')
j=s.index(' {',ix)
s=s[:j]+' needs { Dsp }'+s[j:]
s=s.replace('    s.phase = if s.wide', '''    let pos = Dsp.source3(from.exp(), glide, s.phase, mut s.pulses[at..at + HOP])
    if pos >= 0.0 { s.phase = pos
        return
    }
    s.phase = if s.wide''')
p.write_text(s)
# Retain spelling predictions within a bounded group of requests. No waveform
# or sentence encoding survives. Reset all front-end state every 64 requests.
p=d/'live/main.blood'
s=p.read_text().replace('    while true {\n        let head', '''    let s = front.Scratch.new()
    let uses: u64 = 0
    while true {
        let head''').replace('''        // Nothing is remembered from one text to the next.
        let s = front.Scratch.new()''','''        if uses == 64 {
            s = front.Scratch.new()
            uses = 0
        }
        uses += 1''')
p.write_text(s)
from tensor.depth3 import emit as depth3
p=cpu/'x86.c'
p.write_text(p.read_text()+'\n'+depth3()+'\n')
p=cpu/'product.blood'
p.write_text(p.read_text().replace('extern service Matrix {','''extern service Matrix {
    fn depth3(rows: u64, @ptr a: [f32], @ptr w: [f32], @ptr b: [f32], @ptr mut out: [f32]) = "namaktts_depth3"'''))
p=cpu/'package.blood'
p.write_text(p.read_text().replace('"namaktts_root"', '"namaktts_root", "namaktts_depth3"'))
p=cpu/'student.blood'
s=p.read_text()
a=s.index('        for i in 0..rows { near_row')
b=s.index('        norm_rows',a)
s=s[:a]+'''        assert c == 128
        Matrix.depth3(rows, s.u[from * c..(from + rows + 6) * c], by.near.w, by.near.b, mut s.y[0..rows * c])
'''+s[b:]
s=s.replace('        for o in 0..d {','        let duration_code = d.to_f64().log1p().to_f32() / 4.0\n        for o in 0..d {').replace('f.told[3 * (n + o) + 2] = d.to_f64().log1p().to_f32() / 4.0','f.told[3 * (n + o) + 2] = duration_code')
p.write_text(s)
p=cpu/'layer.blood'
s=p.read_text()
b=s.index('        times(rows, b.expand')
a=s.rindex('        for i in 0..rows {',0,b)
s=s[:a]+'''        assert c == 128
        Matrix.depth3(rows, s.u[from * c..(from + rows + 6) * c], b.depthwise.w, b.depthwise.b, mut s.y[0..rows * c])
'''+s[b:]
write(p,s)
p=cpu/'model.blood'
p.write_text(p.read_text().replace('second: r.plain(all, c, c),','second: r.plain(all, c, c).packed(r.packs),'))

# NamakTTS 0.4. NAMAK-generated, in-process prosody and duration controls.
def amend(path,before,after):
    p=cpu/path
    s=p.read_text()
    assert s.count(before)==1,before
    p.write_text(s.replace(before,after))
amend('fft.blood','extern service Dsp {','''extern service Dsp {
    fn context(index: u64, count: u64) = "namak_context"
    fn rhythm(n: u64, @ptr ids: [u32], @ptr stress: [u32], @ptr mut dur: [u32]) = "namak_rhythm"
    fn curve(n: u64, count: u64, @ptr ids: [u32], @ptr stress: [u32], @ptr dur: [u32], @ptr mut f0: [f32], @ptr mut harmonic: [f32], @ptr mut noise: [f32]) = "namak_curve"''')
amend('package.blood','"namaktts_root"', '"namaktts_root", "namak_context", "namak_curve", "namak_rhythm"')
amend('../live/main.blood','            v.start(m, l, voice,','            voca.Dsp.context(i, said.sentences.len())\n            v.start(m, l, voice,')
rh='Dsp.rhythm(v.read, l.ids, l.stress, mut v.durations)'
amend('speak.blood','    if v.read < n {\n        v.opening','    '+rh+'\n    if v.read < n {\n        v.opening')
amend('speak.blood','            v.sound.grow(known, v.total)','            '+rh+'\n            v.sound.grow(known, v.total)')
call='Dsp.curve(v.total, n, l.ids, l.stress, v.durations, mut v.frames.prosody, mut v.frames.harmonic, mut v.frames.noise)'
amend('speak.blood','    v.sound.start(0, v.total)','    if v.opening == v.total { '+call+' }\n    v.sound.start(0, v.total)')
amend('speak.blood','        v.opening = v.total\n    }','        '+call+'\n        v.opening = v.total\n    }')

# Solve pitch directly in log space. Avoid the redundant exp-log round trip.
p=cpu/'sound.blood'
s=p.read_text()
i=s.index('fn tone(pitch:')
j=s.index('\n',i)
s=s[:i]+'''fn tone(pitch: f32) -> f64 { std.num.clamp(pitch.to_f64(), -1.3862943611198906, 1.0986122886681098) }'''+s[j:]
s=s.replace('let pos = Dsp.source3(from.exp(),','let hz = 200.0 * from.exp()\n    let pos = Dsp.source3(hz,').replace('pulses8(from.exp(),','pulses8(hz,').replace('pulses(from.exp(),','pulses(hz,')
p.write_text(s)

# Skip the interior of extremely quiet filter runs. Sound.start has already
# cleared the wave buffer. Pulse phase always advances, including in pauses.
p=cpu/'sound.blood'
s=p.read_text()
s=s.replace('        if s.filtered != frame {','''        if f.harmonic[frame * wide] < -4.95 && f.harmonic[after * wide] < -4.95 && f.harmonic[frame * wide + 96 + sub % 2] < -4.0 {
            s.harmonic += 1
            continue
        }
        if s.filtered != frame {''')
s=s.replace('        if s.hissed != frame {\n            s.soft.of(mut s.small','''        if f.noise[frame * wide] < -5.35 && f.noise[frame * wide + 32 + sub % 4] < -4.0 {
            s.noise += 1
            continue
        }
        if s.hissed != frame {
            s.soft.of(mut s.small''')
p.write_text(s)
# Soft delivery cues share the original English tokenizer. They change no phones.
p=d/'front/clause.blood'
s=p.read_text().replace('pub struct Sentence {','pub struct Sentence {\n    pub emotion_hint: u64').replace('let out = Sentence { ids:', 'let out = Sentence { emotion_hint: emotion(s.w), ids:')
s=s.replace('pub fn read(d: Data,',Path('src/intent.blood').read_text()+'\npub fn read(d: Data,')
write(p,s)
amend('fft.blood','fn context(index: u64, count: u64)','fn context(index: u64, count: u64, hint: u64)')
amend('../live/main.blood','voca.Dsp.context(i, said.sentences.len())','voca.Dsp.context(i, said.sentences.len(), said.sentences[i].emotion_hint)')

# NAMAK 0.6 voice backend. Keep the scalar and AVX2 path intact.
p=cpu/'x86.c'
p.write_text(p.read_text()+'\n'+Path('namak/tensor/ring6.h.in').read_text())
amend('package.blood','"namaktts_root"','"namaktts_root", "namaktts_ring6"')
amend('fft.blood','extern service Dsp {','''extern service Dsp {
    fn ring6(fw: Plan, iv: Plan, level: f32, @ptr x: [f32], @ptr fe: [f32], @ptr fo: [f32], @ptr be: [f32], @ptr bo: [f32], @ptr az: [f32], @ptr ac: [f32], @ptr asine: [f32], @ptr bz: [f32], @ptr bc: [f32], @ptr bsine: [f32], @ptr nz: [f32], @ptr nc: [f32], @ptr ns: [f32], @ptr hiss: [f32], loud: f32, @ptr mut out: [f32]) -> u64 = "namaktts_ring6"''')
amend('sound.blood','        between(s.filters[frame % 2],','''        if j >= 2 * s.first + 3 {
            let loud6: f32 = -1.0
            let window6: u64 = 0
            if merged {
                if s.hissed != frame {
                    s.soft.of(mut s.big, f.noise[frame * HISS..], NOISE, 0, 1.0, mut s.x, mut s.spectrum, s.wide)
                    s.hissed = frame
                }
                let lo6 = std.num.min(2 * j - 1, 4 * n - 1)
                let hi6 = std.num.min(2 * j, 4 * n - 1)
                let a6 = f.noise[lo6 / 4 * HISS + NOISE + lo6 % 4]
                let b6 = f.noise[hi6 / 4 * HISS + NOISE + hi6 % 4]
                loud6 = (0.5 * (a6 + b6)).exp()
                window6 = j % s.period * 520
            }
            let aa = frame % 2
            let bb = if sub % 2 == 0 { aa } else { after % 2 }
            if Dsp.ring6(s.big.forward, s.big.inverse, f.harmonic[frame * wide + CAUSAL + ANTI + sub % 2].exp(), s.pulses[j * 128..j * 128 + 512], s.big.fore_even, s.big.fore_odd, s.big.back_even, s.big.back_odd, s.filters[aa].size, s.filters[aa].cos, s.filters[aa].sin, s.filters[bb].size, s.filters[bb].cos, s.filters[bb].sin, s.soft.size, s.soft.cos, s.soft.sin, s.hiss[window6..], loud6, mut s.wave[j * 128..j * 128 + 512]) == 1 {
                s.harmonic += 1
                continue
            }
        }
        between(s.filters[frame % 2],''')
# Use upstream joint excitation by default, with the separate 64-sample
# noise advances optionally retained. Never skip a breath or a noisy fricative.
amend('fft.blood','extern service Dsp {','''extern service Dsp {
    fn joint6() -> u64 = "namaktts_joint6"''')
amend('package.blood','"namaktts_ring6"', '"namaktts_ring6", "namaktts_joint6"')
amend('speak.blood','if m.student is .Some(_) { STUDENT_SYNTH }','if m.student is .Some(_) && Dsp.joint6() == 1 { .Merged }')
amend('sound.blood','if f.harmonic[frame * wide] < -4.95','if (!merged || (f.noise[frame * HISS] < -5.35 && f.noise[frame * HISS + NOISE] < -4.0)) && f.harmonic[frame * wide] < -4.95')
p=cpu/'x86.c'
p.write_text(p.read_text()+'\nuint64_t namaktts_joint6(void){return !getenv("NAMAKTTS_SEPARATE");}\n')
# Joint renderer keeps full overlap, with a shorter FFT for the noise branch.
p=cpu/'x86.c'
p.write_text(p.read_text()+'\n'+Path('namak/tensor/grid7.h.in').read_text())
amend('package.blood','"namaktts_joint6"','"namaktts_joint6", "namaktts_grid7"')
amend('fft.blood','extern service Dsp {','''extern service Dsp {
    fn grid7(@ptr re: [f32], @ptr im: [f32], @ptr mut size: [f32], @ptr mut c: [f32], @ptr mut s: [f32]) -> u64 = "namaktts_grid7"''')
amend('sound.blood','''                    s.soft.of(mut s.big, f.noise[frame * HISS..], NOISE, 0, 1.0, mut s.x, mut s.spectrum, s.wide)''','''                    spectrum(mut s.small, f.noise[frame * HISS..], NOISE, 0, mut s.x[0..256], mut s.spectrum)
                    if Dsp.grid7(s.spectrum.re, s.spectrum.im, mut s.soft.size, mut s.soft.cos, mut s.soft.sin) == 0 {
                        s.soft.of(mut s.big, f.noise[frame * HISS..], NOISE, 0, 1.0, mut s.x, mut s.spectrum, s.wide)
                    }''')
# Where a pulse frame influences only skipped windows, advance the oscillator
# with its original FP64 recurrence and omit the unused harmonic series.
amend('sound.blood','    let pos = Dsp.source3(hz, glide, s.phase,','''    let skip7 = frame >= 12 && frame + 3 < n
    if skip7 {
        for q in frame - 1..frame + 3 {
            if f.harmonic[q * HARMONIC] >= -4.95 || f.harmonic[(q + 1) * HARMONIC] >= -4.95 || f.harmonic[q * HARMONIC + 96] >= -4.0 || f.harmonic[q * HARMONIC + 97] >= -4.0 || f.noise[q * HISS] >= -5.35 || f.noise[q * HISS + NOISE] >= -4.0 { skip7 = false
                break
            }
        }
    }
    let pos = Dsp.source3(if skip7 { -hz } else { hz }, glide, s.phase,''')

p=cpu/'x86.c'
p.write_text(p.read_text()+'\n'+Path('namak/tensor/frames8.h.in').read_text())
amend('package.blood','"namaktts_depth3"','"namaktts_depth3", "namaktts_frames8"')
amend('product.blood','extern service Matrix {','''extern service Matrix {
    fn frames8(rows: u64, @ptr x: [f32], @ptr w: [f32], @ptr b: [f32], @ptr mut out: [f32]) -> u64 = "namaktts_frames8"''')
amend('student.blood','        norm_rows(s.y[0..rows * c], by.norm, mut s.t)','''        if Matrix.frames8(rows, s.y[0..rows * c], by.norm.w, by.norm.b, mut s.t) == 0 {
            norm_rows(s.y[0..rows * c], by.norm, mut s.t)
        }''')
