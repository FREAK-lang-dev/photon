#!/usr/bin/env python3
"""Raw DEFLATE dynamic blocks that declare all 32 distance codes (HDIST = 31).

Prints the two byte streams used by packages/photon_test/tests/png_test.fk
(test_inflate_hdist32): literal A, then a length-3 match at distance code 0
(output AAAA) or at the never-valid distance code 30 (must be rejected).
zlib refuses HDIST > 29 outright, so `--check` verifies the encoder logic by
building the same block with 30 codes and decoding it with zlib.
"""
import sys
import zlib


class W:
    def __init__(s): s.bits=[]
    def put(s,v,n):
        for i in range(n): s.bits.append((v>>i)&1)
    def huff(s,code,n):
        for i in reversed(range(n)): s.bits.append((code>>i)&1)
    def bytes(s):
        b=s.bits+[0]*((-len(s.bits))%8)
        return bytes(sum(b[i+j]<<j for j in range(8)) for i in range(0,len(b),8))
order=[16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15]
def block(use30, ndist=32):
    w=W(); w.put(1,1); w.put(2,2)
    w.put(258-257,5); w.put(ndist - 1, 5); w.put(19-4,4)
    cl={0:2,1:3,2:3,17:2,18:2}   # kraft: 3*1/4 + 2*1/8 = 1
    for sym in order: w.put(cl.get(sym,0),3)
    # canonical: len2: 0,17,18 -> 00,01,10 ; len3: 1,2 -> 110,111
    C={0:(0,2),17:(1,2),18:(2,2),1:(6,3),2:(7,3)}
    def e(sym): w.huff(*C[sym])
    def z(n):
        while n>0:
            if n>=11: k=min(n,138); e(18); w.put(k-11,7); n-=k
            elif n>=3: k=min(n,10); e(17); w.put(k-3,3); n-=k
            else: e(0); n-=1
    # litlen (258 syms): 'A'=2, 256=2, 257=1
    z(65); e(2); z(190); e(2); e(1)
    # dist (32 syms): 0=1, 30=1
    for d in range(ndist):
        e(1) if d in (0, ndist - 2) else e(0)
    # litlen canonical: len1: 257 -> 0 ; len2: 65 -> 10, 256 -> 11 ; dist: 0->0, 30->1
    w.huff(2,2)               # 'A'
    w.huff(0,1)               # len sym 257 = length 3
    w.huff(1 if use30 else 0,1)  # dist sym (0 = distance 1)
    w.huff(3,2)               # end
    return w.bytes()


if __name__ == "__main__":
    if "--check" in sys.argv:
        d = zlib.decompressobj(-15)
        assert d.decompress(block(0, ndist=30)) == b"AAAA" and d.eof
        print("ok: encoder matches zlib with 30 distance codes")
    for u in (0, 1):
        print(("good" if u == 0 else "code30"), list(block(u)))
