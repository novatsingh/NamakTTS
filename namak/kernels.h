static void map_rows(D data,D model,Array out,U n,U w,RangeFn fn){
    if(!n)return;
    if(n>data.n/w||n>out.n)fail("row out of range");
    Classifier m={data,model,out.p,0,w};
    balance(fn,&m,n,workers(n,128));
}
#if defined(__AVX512BW__)
__attribute__((target("avx512vnni")))
static int32_t dot_simd(const unsigned char *a,const unsigned char *b,U n){
    __m512i s=_mm512_setzero_si512(),mask=_mm512_set1_epi8((char)128);
    U i=0;
    for(;i+64<=n;i+=64){
        __m512i x=_mm512_loadu_si512(a+i);
        __m512i y=_mm512_xor_si512(_mm512_loadu_si512(b+i),mask);
        s=_mm512_dpbusd_epi32(s,x,y);
    }
    if(i<n){
        U m=(UINT64_C(1)<<(n-i))-1;
        __m512i x=_mm512_maskz_loadu_epi8(m,a+i);
        __m512i y=_mm512_xor_si512(_mm512_maskz_loadu_epi8(m,b+i),mask);
        s=_mm512_dpbusd_epi32(s,x,y);
    }
    return _mm512_reduce_add_epi32(s);
}
#endif
static U signed_dot(D x,D model,U start,U n){
    if(n>x.n||start>model.n||n>model.n-start)fail("index out of range");
#if defined(__AVX512BW__)
    if(namak_ext(11))return (U)dot_simd(x.p,model.p+start,n);
#endif
    int32_t v=0;
    for(U i=0;i<n;i++)v+=(int)x.p[i]*((int)model.p[start+i]-128);
    return (U)v;
}
static D fn_read_view(U argno,U from,U count){
    D f=input(argno);
    if(from>f.n||count>f.n-from)fail("view out of range");
    return (D){f.p+from,count};
}
typedef struct { Classifier rows;const unsigned char *weights; } DotBatch;
#if defined(__AVX512BW__)
__attribute__((target("avx512vnni")))
static inline __attribute__((always_inline)) void bank_fixed(const unsigned char *x,const unsigned char *p,int32_t *scores,U w,U groups){
    __m512i s[8];
    for(U k=0;k<groups;k++)s[k]=_mm512_setzero_si512();
    U off=0;
    /* Combine four adjacent nonzero masks into a single sparse iteration. */
    for(;off+256<=w;off+=256){
        U active=0;
        for(int r=0;r<4;r++){
            __m512i v=_mm512_loadu_si512(x+off+r*64);
            active|=(U)_mm512_test_epi32_mask(v,v)<<(r*16);
        }
        while(active){
            U i=off+4*__builtin_ctzll(active);active&=active-1;
            uint32_t v;memcpy(&v,x+i,4);
            for(U k=0;k<groups;k++)
                s[k]=_mm512_dpbusd_epi32(s[k],_mm512_set1_epi32((int)v),_mm512_loadu_si512(p+i*16*groups+k*64));
        }
    }
    for(;off<w;off+=64){
        __m512i row=off+64<=w?_mm512_loadu_si512(x+off):_mm512_maskz_loadu_epi32((1u<<((w-off)/4))-1,x+off);
        unsigned mask=_mm512_test_epi32_mask(row,row);
        while(mask){
            U i=off+4*__builtin_ctz(mask);mask&=mask-1;
            uint32_t v;memcpy(&v,x+i,4);
            for(U k=0;k<groups;k++)
                s[k]=_mm512_dpbusd_epi32(s[k],_mm512_set1_epi32((int)v),_mm512_loadu_si512(p+i*16*groups+k*64));
        }
    }
    for(U k=0;k<groups;k++)_mm512_storeu_si512(scores+16*k,s[k]);
}
__attribute__((target("avx512vnni")))
static void bank(const unsigned char *x,const unsigned char *p,int32_t *scores,U w,U groups){
    switch(groups){
#define TILES(M) case M:bank_fixed(x,p,scores,w,M);return;
        TILES(1) TILES(2) TILES(3) TILES(4) TILES(5) TILES(6) TILES(7) TILES(8)
#undef TILES
    }
}
#else
static void bank(const unsigned char *x,const unsigned char *p,int32_t *scores,U w,U groups){fail("unavailable vector backend");}
#endif
static void dot_batch(D data,D model,Array out,U n,U w,U k,RangeFn work){
    if(!n)return;
    if(n>data.n/w||n>out.n||k>model.n/w)fail("index out of range");
    unsigned char *p=NULL;
#if defined(__AVX512BW__)
    if(n>=64&&namak_ext(11)){
        U groups=(k+15)/16;
        p=bank_alloc(w*16*groups);
        if(p)memset(p,0,w*16*groups);
        if(p)for(U j=0;j<k;j++)for(U i=0;i<w;i++)
            p[((i/4)*groups+j/16)*64+4*(j%16)+i%4]=model.p[j*w+i]^128;
    }
#endif
    DotBatch ctx={{data,model,out.p,k,w},p};
    balance(work,&ctx,n,workers(n,128));free(p);
}
// Hoist bounds once for affine model slices. Keep u64 modular arithmetic.
static U weighted_sum(Array a,D m,U start,U width) {
    if(width>a.n||start>m.n||width>m.n-start)fail("index out of range");
    const unsigned char *p=m.p+start;
    U s=0;
#if defined(__AVX512BW__)
    if(width==32){
        __m512i x0=_mm512_loadu_si512(a.p),x1=_mm512_loadu_si512(a.p+8);
        __m512i x2=_mm512_loadu_si512(a.p+16),x3=_mm512_loadu_si512(a.p+24);
        __m512i big=_mm512_or_si512(_mm512_or_si512(x0,x1),_mm512_or_si512(x2,x3));
#ifndef NAMAK_NO_PAIRED_DOT
        if(!_mm512_cmpgt_epu64_mask(big,_mm512_set1_epi64(32767))){
            __m512i v=_mm512_castsi128_si512(_mm512_cvtepi64_epi16(x0));
            v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x1),1);
            v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x2),2);
            v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x3),3);
            __m512i m=_mm512_sub_epi16(_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)p)),_mm512_set1_epi16(128));
            return (U)_mm512_reduce_add_epi32(_mm512_madd_epi16(v,m));
        }
#endif
        if(!_mm512_cmpgt_epu64_mask(big,_mm512_set1_epi64(65535))){
            __m512i lo=_mm512_inserti64x4(_mm512_castsi256_si512(_mm512_cvtepi64_epi32(x0)),_mm512_cvtepi64_epi32(x1),1);
            __m512i hi=_mm512_inserti64x4(_mm512_castsi256_si512(_mm512_cvtepi64_epi32(x2)),_mm512_cvtepi64_epi32(x3),1);
            __m512i a0=_mm512_sub_epi32(_mm512_cvtepu8_epi32(_mm_loadu_si128((const __m128i*)p)),_mm512_set1_epi32(128));
            __m512i a1=_mm512_sub_epi32(_mm512_cvtepu8_epi32(_mm_loadu_si128((const __m128i*)(p+16))),_mm512_set1_epi32(128));
            return (U)_mm512_reduce_add_epi32(_mm512_add_epi32(_mm512_mullo_epi32(lo,a0),_mm512_mullo_epi32(hi,a1)));
        }
    }
#endif
    for(U i=0;i<width;i++)s+=a.p[i]*((U)p[i]-128);
    return s;
}

/* Preserve source-order tie handling and unsigned wrapping, including bias. */
static inline void score_max32(Array a,D model,U off,U n,U bias,U *best,U *winner){
    if(a.n<32||off>model.n||n>(model.n-off)/32)fail("index out of range");
#if defined(__AVX512BW__)
    __m512i x0=_mm512_loadu_si512(a.p),x1=_mm512_loadu_si512(a.p+8);
    __m512i x2=_mm512_loadu_si512(a.p+16),x3=_mm512_loadu_si512(a.p+24);
    __m512i bits=_mm512_or_si512(_mm512_or_si512(x0,x1),_mm512_or_si512(x2,x3));
    if(!_mm512_cmpgt_epu64_mask(bits,_mm512_set1_epi64(32767))){
        /* 32 * 32767 * 128 < INT32_MAX. One pack serves the entire bank. */
        __m512i v=_mm512_castsi128_si512(_mm512_cvtepi64_epi16(x0));
        v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x1),1);
        v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x2),2);
        v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x3),3);
        /* In this range every bounded dot plus bias fits without unsigned
           wrap. Reduce four independent candidate scores in parallel. */
#ifndef NAMAK_NO_SCORE_GROUP
        if(bias>=UINT64_C(134217728) && bias<=UINT64_MAX-UINT64_C(134217728)){
            U c=0;
            for(;c+4<=n;c+=4){
                int32_t delta[4];
                #pragma GCC unroll 4
                for(unsigned row=0;row<4;row++){
                    const unsigned char *p=model.p+off+(c+row)*32;
                    __m512i w=_mm512_sub_epi16(_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)p)),_mm512_set1_epi16(128));
                    delta[row]=_mm512_reduce_add_epi32(_mm512_madd_epi16(v,w));
                }
                unsigned x=delta[1]>delta[0],y=2+(delta[3]>delta[2]);
                unsigned lane=delta[y]>delta[x]?y:x;
                U score=bias+(U)delta[lane];
                if(score>*best){*best=score;*winner=c+lane;}
            }
            for(;c<n;c++){
                U score=bias+weighted_sum(a,model,off+c*32,32);
                if(score>*best){*best=score;*winner=c;}
            }
            return;
        }
#endif
        for(U c=0;c<n;c++){
            const unsigned char *p=model.p+off+c*32;
            __m512i w=_mm512_sub_epi16(_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)p)),_mm512_set1_epi16(128));
            U score=bias+(U)_mm512_reduce_add_epi32(_mm512_madd_epi16(v,w));
            if(score>*best){*best=score;*winner=c;}
        }
        return;
    }
#endif
    for(U c=0;c<n;c++){
        U score=bias+weighted_sum(a,model,off+c*32,32);
        if(score>*best){*best=score;*winner=c;}
    }
}
