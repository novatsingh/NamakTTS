"""Optional English respellings and rupee amounts. One pass, no recursive expansion."""
import re,json
from pathlib import Path
MONEY=re.compile(r'₹\s*((?:\d[\d,]*\d|\d))(?:\.(\d{1,2}))?(?!\d)')
def amount(m):
    n=m[1].replace(',','')
    fraction=((m[2] or '')+'00')[:2]
    return n+(' rupee' if n=='1' else ' rupees')+(' and '+str(int(fraction))+' paise' if int(fraction) else '')
class Dictionary:
    def __init__(self,path=None):
        self.words=json.loads(Path(path or Path(__file__).with_name('dictionary.json')).read_text(encoding='utf-8'))
        if not isinstance(self.words,dict) or any(not k or not isinstance(v,str) or not v.strip() or '\x00' in v for k,v in self.words.items()):
            raise ValueError('Dictionary needs nonempty words and pronunciations')
        self.keys=tuple(self.words)
        self.matches=re.compile(r'(?<!\w)(?:'+'|'.join(map(re.escape,sorted(self.words,key=len,reverse=True)))+r')(?!\w)')
    def apply(self,b):
        s=b.decode('utf-8')
        if '₹' in s:s=MONEY.sub(amount,s)
        if any(k in s for k in self.keys):s=self.matches.sub(lambda m:self.words[m[0]],s)
        b=s.encode('utf-8')
        if len(b)>65536:raise ValueError('Expanded input exceeds 64 KiB')
        return b
