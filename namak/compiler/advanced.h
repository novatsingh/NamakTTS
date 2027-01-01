typedef struct {D data;U partial[MAX_JOBS][8];} Window;
static U window_run(D data,U first,RangeFn fn){
    if(first>=data.n)return 0;
    U n=data.n-first,total=0;
    Window w={.data=data};
    int jobs=workers(n,2097152);
    schedule(fn,&w,n,jobs);
    for(int j=0;j<jobs;j++)total+=w.partial[j][0];
    return total;
}
#include <stdatomic.h>
/* Contiguous local queues. Each task owns complete rows, including every output write. */
typedef struct {atomic_uint_fast64_t next; U end; char pad[48];} Queue;
typedef struct {Queue queues[MAX_JOBS]; int n;U tile;void *ctx;RangeFn fn;} Steal;
static void consume(void *arg,U begin,U end,int id){
    Steal *s=arg;
    for(int k=0;k<s->n;k++){
        Queue *q=s->queues+(id+k)%s->n;
        for(;;){
            U i=atomic_fetch_add_explicit(&q->next,s->tile,memory_order_relaxed);
            if(i>=q->end)break;
            s->fn(s->ctx,i,least(q->end,i+s->tile),id);
        }
    }
}
static void balance(RangeFn fn,void *arg,U n,int jobs){
    if(n<256||jobs==1){schedule(fn,arg,n,jobs);return;}
    Steal s={.n=jobs,.tile=n<(U)jobs*512?8:n>(U)jobs*8192?64:32,.ctx=arg,.fn=fn};
    for(int i=0;i<jobs;i++){
        atomic_init(&s.queues[i].next,n*i/jobs);
        s.queues[i].end=n*(i+1)/jobs;
    }
    schedule(consume,&s,jobs,jobs);
}
#if defined(__AVX512BW__) && !defined(NAMAK_SCALAR) && (defined(__GNUC__) || defined(__clang__))
typedef struct {Classifier *c;int32_t *bias;unsigned char *packed;U div;} Matrix;
/* Rows are unsigned. Subtracting 128 from every weight adds a constant
   to every candidate score for this row. This preserves first-minimum ties. */
__attribute__((target("avx512vnni")))
static inline __attribute__((always_inline)) void dot_fixed(void *arg,U from,U end,U groups){
    Matrix *m=arg; Classifier *c=m->c;

    for(U i=from;i<end;i++){
        __m512i sums[8];
        for(U j=0;j<groups;j++)sums[j]=_mm512_setzero_si512();
        const unsigned char *x=c->data.p+i*c->width;
        U off=0;
#ifndef NAMAK_SMALL_MASK
        if(groups==1)for(;off+256<=c->width;off+=256){
            U live=0;
            for(int lane=0;lane<4;lane++){
                __m512i v=_mm512_loadu_si512(x+off+64*lane);
                live|=(U)_mm512_test_epi32_mask(v,v)<<(16*lane);
            }
            while(live){
                U pos=off+4*__builtin_ctzll(live);live&=live-1;
                uint32_t word;memcpy(&word,x+pos,4);
                sums[0]=_mm512_dpbusd_epi32(sums[0],_mm512_set1_epi32((int)word),_mm512_loadu_si512(m->packed+16*pos));
            }
        }
#endif
        for(;off<c->width;off+=64){
            __m512i row=off+64<=c->width?_mm512_loadu_si512(x+off):_mm512_maskz_loadu_epi32((1u<<((c->width-off)/4))-1,x+off);
            unsigned active=_mm512_test_epi32_mask(row,row);
            while(active){
            U b=off+4*__builtin_ctz(active);active&=active-1;
            uint32_t word;memcpy(&word,x+b,4);
            __m512i a=_mm512_set1_epi32((int)word);
            const unsigned char *weights=m->packed+b*16*groups;
            for(U j=0;j<groups;j++)
                sums[j]=_mm512_dpbusd_epi32(sums[j],a,_mm512_loadu_si512(weights+j*64));
        }
        }
        /* Keep the lowest label per lane, then resolve ties across lanes. */
        __m512i best=_mm512_set1_epi32(INT32_MAX);
        __m512i indices=_mm512_setzero_si512();
        const __m512i lane=_mm512_setr_epi32(0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15);
        for(U j=0;j<groups;j++){
            __m512i bias=_mm512_loadu_si512(m->bias+j*16);
            __m512i value=_mm512_sub_epi32(bias,_mm512_slli_epi32(sums[j],1));
            __m512i labels=_mm512_add_epi32(lane,_mm512_set1_epi32((int)(16*j)));
            __mmask16 update=_mm512_cmplt_epi32_mask(value,best)&_mm512_cmplt_epi32_mask(labels,_mm512_set1_epi32((int)c->k));
            best=_mm512_mask_mov_epi32(best,update,value);
            indices=_mm512_mask_mov_epi32(indices,update,labels);
        }
        __m512i target=_mm512_set1_epi32(_mm512_reduce_min_epi32(best));
        U winner=_mm512_mask_reduce_min_epi32(_mm512_cmpeq_epi32_mask(best,target),indices);
        c->out[i]=winner/m->div;
    }
}
__attribute__((target("avx512vnni")))
static void dot_rows(void *arg,U from,U end,int id){
    U n=(((Matrix*)arg)->c->k+15)/16;
    switch(n){
#define CASE(M) case M:dot_fixed(arg,from,end,M);return;
        CASE(1) CASE(2) CASE(3) CASE(4) CASE(5) CASE(6) CASE(7) CASE(8)
#undef CASE
    }
}
#endif
static void plan_rows(D data,D model,Array dst,U rows,U k,U w,U div,RangeFn fallback){
    if(!rows)return;
    if(rows>data.n/w||k>model.n/w)fail("slice out of range");
    if(rows>dst.n)fail("index out of range");
    Classifier c={data,model,dst.p,k,w};
    int jobs=workers(rows,most(1,1048576/(w*k)));
#if defined(__AVX512BW__) && !defined(NAMAK_SCALAR) && (defined(__GNUC__) || defined(__clang__))
    /* w <= 8192 bounds the dot product and doubled signed score in int32. */
    if(k>=8&&k<=128&&w<=8192&&w%4==0&&rows>=128&&namak_ext(11)){
        int32_t bias[128]={0};
        U groups=(k+15)/16;
        unsigned char *p=bank_alloc(w*16*groups);
        if(p){
            memset(p,0,w*16*groups);
            for(U j=0;j<k;j++)for(U b=0;b<w;b++){
                unsigned v=model.p[j*w+b];
                bias[j]+=v*v;
                p[((b/4)*groups+j/16)*64+(j%16)*4+b%4]=v^128;
            }
            Matrix m={&c,bias,p,div};
            balance(dot_rows,&m,rows,jobs);free(p);return;
        }
    }
#endif
    balance(fallback,&c,rows,jobs);
}
typedef struct {D data;Flags flags;U first;U partial[MAX_JOBS][8];} Probes;
static void probe_part(void *arg,U l,U h,int id){
    Probes *j=arg;
    U sum=0,count=0;
    const unsigned char *p=j->data.p+j->first*4;
    U i=l;
#if defined(__AVX512BW__) && !defined(NAMAK_NO_GATHER)
    __m512i bound=_mm512_set1_epi32((int)j->flags.n);
    __m512i totals=_mm512_setzero_si512();
    for(;i+16<=h;i+=16){
        __m512i keys=_mm512_loadu_si512(p+i*4);
        if(_mm512_cmpge_epu32_mask(keys,bound))fail("index out of range");
        __m512i slots=_mm512_srli_epi32(keys,5);
        __m512i flags=_mm512_i32gather_epi32(slots,j->flags.p,4);
        __m512i bits=_mm512_sllv_epi32(_mm512_set1_epi32(1),_mm512_and_si512(keys,_mm512_set1_epi32(31)));
        __mmask16 hit=_mm512_test_epi32_mask(flags,bits);
        count+=__builtin_popcount(hit);
        __m512i v=_mm512_maskz_mov_epi32(hit,keys);
        totals=_mm512_add_epi64(totals,_mm512_add_epi64(_mm512_and_si512(v,_mm512_set1_epi64(0xffffffffu)),_mm512_srli_epi64(v,32)));
    }
    U buf[8];_mm512_storeu_si512(buf,totals);
    for(int lane=0;lane<8;lane++)sum+=buf[lane];
#endif
    for(;i<h;i++){
        uint32_t key;memcpy(&key,p+i*4,4);
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
        key=__builtin_bswap32(key);
#endif
        U hit=fget(j->flags,key);count+=hit;sum+=hit*key;
    }
    j->partial[id][0]=count;j->partial[id][1]=sum;
}
static void probe_flags(D d,U first,Flags flags,U *count,U *sum){
    if(first>=d.n/4)return;
    U n=d.n/4-first;int jobs=workers(n,196608);
    Probes j={.data=d,.flags=flags,.first=first};
    schedule(probe_part,&j,n,jobs);
    for(int i=0;i<jobs;i++){*count+=j.partial[i][0];*sum+=j.partial[i][1];}
}
static void json_str(D d){
    putchar('"');
    for(U i=0;i<d.n;i++){
        unsigned v=d.p[i];
        if(v<32)printf("\\u%04x",v);
        else{if(v=='"'||v=='\\')putchar('\\');putchar(v);}
    }
    putchar('"');
}
/* Strict ASCII decimal. Fast division when significand and scale are both
   exactly representable. strtod handles long mantissas and signed exponents. */
static double fn_parse_f64(D x){
    if(x.n==0||x.n>1024)fail("invalid decimal length");
    U i=0,n=0,digits=0,frac=0,scale=1;
    bool neg=x.p[0]=='-';
    if(neg||x.p[0]=='+')i++;
    while(i<x.n&&x.p[i]>='0'&&x.p[i]<='9'){
        n=n*10+x.p[i++]-48;digits++;
    }
    if(i<x.n&&x.p[i]=='.'){
        i++;
        while(i<x.n&&x.p[i]>='0'&&x.p[i]<='9'){
            n=n*10+x.p[i++]-48;digits++;scale*=10;frac++;
        }
    }
    if(!digits)fail("invalid decimal");
    if(i==x.n&&digits<=15&&frac<=15){
        double v=(double)n/(double)scale;
        return neg?-v:v;
    }
    if(i<x.n&&(x.p[i]=='e'||x.p[i]=='E')){
        i++;if(i<x.n&&(x.p[i]=='-'||x.p[i]=='+'))i++;
        U first=i;
        while(i<x.n&&x.p[i]>='0'&&x.p[i]<='9')i++;
        if(i==first)fail("empty exponent");
    }
    if(i!=x.n)fail("invalid decimal");
    char buf[1025],*end;
    memcpy(buf,x.p,x.n);buf[x.n]=0;
    double result=strtod(buf,&end);
    if(end!=buf+x.n||!isfinite(result))fail("decimal outside f64 range");
    return result;
}
