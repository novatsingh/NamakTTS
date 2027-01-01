"""Warm synthesis throughput. Run from any directory on a supported Linux CPU."""
import argparse,statistics,time
from namaktts import ROOT,FREQ,Pool
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--jobs',type=int,default=1,choices=range(1,17))
p.add_argument('--rounds',type=int,default=7,choices=range(1,101))
a=p.parse_args()
items=[s.strip().encode() for s in (ROOT/'tests/21.txt').read_text().splitlines() if s.strip()]
assert len(items)==21
with Pool(a.jobs) as pool:
    def render():
        return sum(len(b) for b in pool.ordered(items))
    count=render()
    times=[]
    for _ in range(a.rounds):
        start=time.perf_counter()
        actual=render()
        times.append(time.perf_counter()-start)
        assert actual==count and actual>0
duration=count/(2*FREQ)
print(f'{len(items)} prompts, {duration:.3f} seconds of PCM, {a.jobs} worker(s)')
print('Round times (seconds)',*(round(t,5) for t in times))
print(f'Median warm aggregate throughput {duration/statistics.median(times):.1f}x real time')
