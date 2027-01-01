from pathlib import Path
import subprocess as sp, re
d=Path("generated")
p=d/'live/main.blood'
orig=p.read_text()
p.write_text('''namespace live
pub fn main() -> u8 {
    provide { voca.Blas, voca.Dsp, voca.Matrix } {
        let weights = Vec.filled<f32>(945296,0.0)
        let raw = Vec.filled<u8>(5134366,0)
        let text = Vec.filled<u8>(4096,0)
        let used = voca.Matrix.input(mut weights, mut raw, mut text)
        let m = voca.Model.small(weights, "c 128\\ntext 3\\ntext_ff 256\\nsteps 4\\nff 384\\nkernel 7\\npredictor 96\\n")
        let d = front.Data.load(raw)
        let voice: u64 = 0
        let v = voca.Voice.new(m, false)
        let s = front.Scratch.new()
        let said = front.speak(d, text[0..used], mut s)
'''+orig[orig.index('        for i in 0..said.sentences.len()'):orig.index('            v.start(')]+'''            v.start(m,l,voice,false)
            let ready = v.more(m,l,voice,1 << 32)
            if ready > 0 { voca.Matrix.put(v.sound.wave[voca.FRONT..voca.FRONT+ready],ready) }
        }
        return 0
    }
}
''')
p=d/'cpu/product.blood'
p.write_text(p.read_text().replace('extern service Matrix {','''extern service Matrix {
    fn input(@ptr mut w: [f32], @ptr mut raw: [u8], @ptr mut text: [u8]) -> u64 = "namak_input"'''))
p=d/'cpu/package.blood'
p.write_text(p.read_text().replace('symbols: [','symbols: ["namak_input", '))
sp.run(['blood','build','live.main','--emit','ir','-o','ir'],cwd=d,check=True)
files=list((d/'ir').glob('*.ll'))
for p in files:
 s=p.read_text()
 if 'define hidden fastcc noundef i8 @blood$live_live.main' in s:
  name=re.search(r'define hidden fastcc noundef i8 @([^ (]+live_live.main[^ (]+)',s)[1]
  p.write_text(s+'\ndefine i8 @synthesize() {\n  %x = call fastcc i8 @'+name+'()\n ret i8 %x\n}\n')
sp.run(['llvm-link',*files,'-o','generated/reduced.bc'],check=True)
sp.run(["llvm-dis","generated/reduced.bc","-o","generated/whole.ll"],check=True)
