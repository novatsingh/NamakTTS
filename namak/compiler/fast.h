static U load32(D d,U i){
    if(i>d.n||d.n-i<4)fail("index out of range");
    uint32_t v;memcpy(&v,d.p+i,4);
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
    return __builtin_bswap32(v);
#else
    return v;
#endif
}
typedef struct {unsigned char *p; U n;} Flags;
static Flags make_flags(Flags *slot,U n){
    if(n>33554432)fail("array too large");
    if(!slot->p || slot->n<n){
        unsigned char *next=realloc(slot->p,n?((n+31)/32)*4:1);
        if(!next)fail("allocation failed");
        slot->p=next;
    }
    slot->n=n;
    memset(slot->p,0,((n+31)/32)*4);
    return *slot;
}
static U fget(Flags a,U i){if(i>=a.n)fail("index out of range");return (a.p[i>>3]>>(i&7))&1;}
static void fput(Flags a,U i,U v){
    if(i>=a.n)fail("index out of range");
    unsigned char m=1u<<(i&7);
    if(v)a.p[i>>3]|=m;else a.p[i>>3]&=~m;
}
static inline U squared(D a,D b){
    if(b.n<a.n)fail("index out of range");
    U sum=0,i=0;
    /* Each partial covers <= 16384 bytes. Even the horizontal sum fits i32. */
    while(i<a.n){
        U end=i+least(16384,a.n-i);
#if defined(__AVX512BW__) && !defined(NAMAK_SCALAR)
        __m512i s=_mm512_setzero_si512();
        for(;i+32<=end;i+=32){
            __m512i x=_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)(a.p+i)));
            __m512i y=_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)(b.p+i)));
            __m512i z=_mm512_sub_epi16(x,y);
            s=_mm512_add_epi32(s,_mm512_madd_epi16(z,z));
        }
        sum+=(unsigned)_mm512_reduce_add_epi32(s);
#elif defined(__AVX2__) && !defined(NAMAK_SCALAR)
        __m256i s=_mm256_setzero_si256();
        for(;i+16<=end;i+=16){
            __m256i x=_mm256_cvtepu8_epi16(_mm_loadu_si128((const __m128i*)(a.p+i)));
            __m256i y=_mm256_cvtepu8_epi16(_mm_loadu_si128((const __m128i*)(b.p+i)));
            __m256i z=_mm256_sub_epi16(x,y);
            s=_mm256_add_epi32(s,_mm256_madd_epi16(z,z));
        }
        uint32_t v[8];_mm256_storeu_si256((__m256i*)v,s);
        for(int j=0;j<8;j++)sum+=v[j];
#endif
        for(;i<end;i++){int v=(int)a.p[i]-b.p[i];sum+=v*v;}
    }
    return sum;
}
typedef struct {D data,model;U *out,k,width;} Classifier;
static void infer_part(void *ctx,U l,U r,int id){
    Classifier *c=ctx;
    for(U i=l;i<r;i++){
        U label=0,minval=UINT64_MAX;
        D x={c->data.p+i*c->width,c->width};
        for(U k=0;k<c->k;k++){
            U score=squared(x,(D){c->model.p+k*c->width,c->width});
            if(score<minval){minval=score;label=k;}
        }
        c->out[i]=label;
    }
}
static void classify_rows(D data,D model,Array dst,U rows,U k,U w,RangeFn kernel){
    if(!rows)return;
    if(rows>data.n/w || k>model.n/w)fail("slice out of range");
    if(rows>dst.n)fail("index out of range");
    Classifier c={data,model,dst.p,k,w};
    schedule(kernel,&c,rows,workers(rows,most(1,1048576/(w*k))));
}
static void print_array(Array a){
    char buf[16384];size_t used=0;
    U i=0;
#if defined(__AVX512BW__) && !defined(NAMAK_NO_LABEL_PACK)
    for(;i+32<=a.n;i+=32){
        __m512i x[4],top=_mm512_setzero_si512();
        for(int k=0;k<4;k++){
            x[k]=_mm512_loadu_si512(a.p+i+k*8);
            top=_mm512_max_epu64(x[k],top);
        }
        if(_mm512_cmpgt_epu64_mask(top,_mm512_set1_epi64(9)))break;
        __m512i v=_mm512_castsi128_si512(_mm512_cvtepi64_epi16(x[0]));
        v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x[1]),1);
        v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x[2]),2);
        v=_mm512_inserti32x4(v,_mm512_cvtepi64_epi16(x[3]),3);
        if(used+64>sizeof buf){fwrite(buf,1,used,stdout);used=0;}
        _mm512_storeu_si512(buf+used,_mm512_add_epi16(v,_mm512_set1_epi16(0x0a30)));
        used+=64;
    }
#endif
    for(;i<a.n;i++){
        if(used+24>sizeof buf){fwrite(buf,1,used,stdout);used=0;}
        if(a.p[i]<10){buf[used++]='0'+a.p[i];buf[used++]='\n';}
        else used+=render_u64(buf+used,a.p[i]);
    }
    if(used)fwrite(buf,1,used,stdout);
}
