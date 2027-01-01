"""Bounded, continuous production of individual audio buffers in input order."""
from namaktts import Pool, NAMAKTTS
from itertools import islice
import os

class Service:
    """One caller at a time. Supply an iterable of independent UTF-8 lines.
    Each output is a complete 24 kHz signed little-endian mono PCM buffer.
    A window holds up to 256 lines and is rendered before it is returned.
    """
    def __init__(self,workers=9,exe=NAMAKTTS,cores=None,**options):
        if cores is None:cores=sorted(os.sched_getaffinity(0))
        if len(cores)<workers:raise ValueError('Not enough selected CPU slots')
        self.pool=Pool(workers,exe,cores[:workers],**options)
    def windows(self,lines,limit=256):
        if not 1<=limit<=256:raise ValueError('Window must be between 1 and 256 lines')
        lines=iter(lines)
        while True:
            chunk=list(islice(lines,limit))
            if not chunk:break
            yield list(self.pool.ordered(chunk))
    def close(self):self.pool.close()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
