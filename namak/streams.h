static void rolling_sum(void *,U,U,int);
typedef struct {D data;U width,cut,partial[MAX_JOBS][8];} Stream;
static U stream_exec(D d,U first,U width,U cut,RangeFn work){
    if(d.n<=first)return 0;
    U n=d.n-first,z=0;
    int jobs=workers(n,work==rolling_sum?1572864:2097152);
    Stream j={.data=d,.width=width,.cut=cut};
    schedule(work,&j,n,jobs);
    for(int i=0;i<jobs;i++)z+=j.partial[i][0];
    return z;
}
static void rolling_sum(void *v,U i,U h,int id){
    Stream *j=v;U n=j->width,s=0,hits=0;
    const unsigned char *p=j->data.p;
    if(i<h){
        for(U k=0;k<n-1;k++)s+=p[i+k];
#if defined(__AVX512BW__) && !defined(NAMAK_NO_PREFIX)
        __m512i zero=_mm512_setzero_si512();
        if(j->cut>255*n){j->partial[id][0]=0;return;}
        if(i<h){s+=p[i+n-1];hits+=s>=j->cut;i++;}
        /* 32 simultaneous windows. Prefix arithmetic uses the ring modulo
           2^16. The final sums are exact for widths up to 65535/255. */
#ifndef NAMAK_WIDE_PREFIX
        if(n<=257 && i+32<=h){
            __m512i carry=_mm512_set1_epi16((short)s);
            __m512i cut=_mm512_set1_epi16((short)j->cut);
            __m512i last=_mm512_set1_epi16(31);
            for(;i+32<=h;i+=32){
                __m512i a=_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)(p+i+n-1)));
                __m512i b=_mm512_cvtepu8_epi16(_mm256_loadu_si256((const __m256i*)(p+i-1)));
                __m512i x=_mm512_sub_epi16(a,b);
                __m512i prev=_mm512_set_epi16(30,29,28,27,26,25,24,23,22,21,20,19,18,17,16,15,14,13,12,11,10,9,8,7,6,5,4,3,2,1,0,-1);
                x=_mm512_add_epi16(x,_mm512_maskz_permutexvar_epi16(0xfffffffe,prev,x));
                x=_mm512_add_epi16(x,_mm512_alignr_epi32(x,zero,15));
                x=_mm512_add_epi16(x,_mm512_alignr_epi32(x,zero,14));
                x=_mm512_add_epi16(x,_mm512_alignr_epi32(x,zero,12));
                x=_mm512_add_epi16(x,_mm512_alignr_epi32(x,zero,8));
                __m512i total=_mm512_add_epi16(x,carry);
                carry=_mm512_add_epi16(carry,_mm512_permutexvar_epi16(last,x));
                hits+=__builtin_popcount(_mm512_cmpge_epu16_mask(total,cut));
            }
            s=(uint16_t)_mm_cvtsi128_si32(_mm512_castsi512_si128(carry));
        }
#endif
        for(;i+16<=h;i+=16){
            __m512i enter=_mm512_cvtepu8_epi32(_mm_loadu_si128((const __m128i*)(p+i+n-1)));
            __m512i leave=_mm512_cvtepu8_epi32(_mm_loadu_si128((const __m128i*)(p+i-1)));
            __m512i x=_mm512_sub_epi32(enter,leave);
            #define SHIFT_ADD(D,M) x=_mm512_add_epi32(x,_mm512_alignr_epi32(x,zero,16-(D)))
            SHIFT_ADD(1,0xfffe);SHIFT_ADD(2,0xfffc);SHIFT_ADD(4,0xfff0);SHIFT_ADD(8,0xff00);
            #undef SHIFT_ADD
            x=_mm512_add_epi32(x,_mm512_set1_epi32((int)s));
            hits+=__builtin_popcount(_mm512_cmpge_epu32_mask(x,_mm512_set1_epi32((int)j->cut)));
            s=(unsigned)_mm_extract_epi32(_mm512_extracti32x4_epi32(x,3),3);
        }
        if(i<h)s-=p[i-1];
#endif
        for(;i<h;i++){
            s+=p[i+n-1];hits+=s>=j->cut;s-=p[i];
        }
    }
    j->partial[id][0]=hits;
}
static void change_count(void *v,U i,U h,int id){
    Stream *j=v;const unsigned char *p=j->data.p;
    U lag=j->width,t=j->cut,hits=0;
#if defined(__AVX512BW__)
    #pragma GCC unroll 4
    for(;i+64<=h;i+=64){
        __m512i x=_mm512_loadu_si512(p+i),y=_mm512_loadu_si512(p+i+lag);
        __m512i diff=_mm512_or_si512(_mm512_subs_epu8(x,y),_mm512_subs_epu8(y,x));
        hits+=__builtin_popcountll(_mm512_cmpgt_epu8_mask(diff,_mm512_set1_epi8((char)t)));
    }
#elif defined(__AVX2__)
    for(;i+32<=h;i+=32){
        __m256i x=_mm256_loadu_si256((const __m256i*)(p+i)),y=_mm256_loadu_si256((const __m256i*)(p+i+lag));
        __m256i diff=_mm256_sub_epi8(_mm256_max_epu8(x,y),_mm256_min_epu8(x,y));
        __m256i above=_mm256_subs_epu8(diff,_mm256_set1_epi8((char)t));
        hits+=32-__builtin_popcount(_mm256_movemask_epi8(_mm256_cmpeq_epi8(above,_mm256_setzero_si256())));
    }
#endif
    for(;i<h;i++)hits+=(p[i]+t<p[i+lag]||p[i+lag]+t<p[i]);
    j->partial[id][0]=hits;
}
static void prefix_search(void *v,U i,U h,int id){
    Stream *j=v;const unsigned char *key=j->data.p,*p=key+j->width;
    U n=j->width,hits=0;
#if defined(__AVX512BW__)
    U left=0,right=n-1;
    /* On long documents, select two positions using a sample of candidate starts.
       All matching candidates are verified against the full key. */
    bool rare=false;
    if(h-i>131072 && n>2 && n<=16){
        U freq[16]={0},best=UINT64_MAX;
        for(int r=0;r<12;r++){
            U x=i+(h-i-64)*r/12;
            for(U k=0;k<n;k++){
                __m512i v=_mm512_loadu_si512(p+x+k);
                freq[k]+=__builtin_popcountll(_mm512_cmpeq_epi8_mask(v,_mm512_set1_epi8(key[k])));
            }
        }
        for(U k=0;k<n;k++)if(freq[k]<best){best=freq[k];left=k;}
        rare=best==0;
        best=UINT64_MAX;
        for(U k=0;k<n;k++)if(k!=left){
            U hits=0;
            for(int r=0;r<12;r++){
                U x=i+(h-i-64)*r/12;
                U m=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+x+left),_mm512_set1_epi8(key[left]));
                hits+=__builtin_popcountll(m&_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+x+k),_mm512_set1_epi8(key[k])));
            }
            if(hits<best){best=hits;right=k;}
        }
    }
    __m512i a=_mm512_set1_epi8(key[left]),b=_mm512_set1_epi8(key[right]);
    /* Sampling only selects a filter. Even a lone rare byte requires
       exact verification, including overlapping matches across lanes. */
#ifndef NAMAK_NO_RARE
    if(rare)for(;i+256<=h;i+=256){
        U m[4];
        for(int r=0;r<4;r++)m[r]=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+i+r*64+left),a);
        if(!(m[0]|m[1]|m[2]|m[3]))continue;
        if(__builtin_popcountll(m[0]|m[1]|m[2]|m[3])>12)break;
        for(int r=0;r<4;r++)while(m[r]){
            const unsigned char *x=p+i+64*r+__builtin_ctzll(m[r]);
            hits+=n==6?!memcmp(x,key,6):!memcmp(x,key,n);m[r]&=m[r]-1;
        }
    }
#endif
    /* Test four candidate blocks together. Resolve sparse positives exactly. */
    if(n>=3 && n<=16)for(;i+256<=h;i+=256){
        U masks[4];
        for(int k=0;k<4;k++)
            masks[k]=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+i+k*64+left),a)&
                     _mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+i+k*64+right),b);
        if(!(masks[0]|masks[1]|masks[2]|masks[3]))continue;
        for(int k=0;k<4;k++){
            U m=masks[k];const unsigned char *base=p+i+k*64;
            if(__builtin_popcountll(m)>8){
                for(U t=0;t<n&&m;t++)
                    m&=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(base+t),_mm512_set1_epi8(key[t]));
                hits+=__builtin_popcountll(m);
            }else while(m){
                const unsigned char *x=base+__builtin_ctzll(m);
                hits+=n==6?!memcmp(x,key,6):!memcmp(x,key,n);
                m&=m-1;
            }
        }
    }
    for(;i+64<=h;i+=64){
        U mask=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+i+left),a)&
               _mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+i+right),b);
        if(n==2){hits+=__builtin_popcountll(mask);continue;}
        if(__builtin_popcountll(mask)>8){
            for(U k=0;k<n&&mask;k++)
                mask&=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+i+k),_mm512_set1_epi8(key[k]));
            hits+=__builtin_popcountll(mask);
        }else while(mask){
            const unsigned char *x=p+i+__builtin_ctzll(mask);
            hits+=n==6?!memcmp(x,key,6):!memcmp(x,key,n);
            mask&=mask-1;
        }
    }
#endif
    while(i<h){
        const unsigned char *x=memchr(p+i,*key,h-i);
        if(!x)break;
        hits+=!memcmp(x+1,key+1,n-1);
        i=(U)(x-p)+1;
    }
    j->partial[id][0]=hits;
}
/* Each worker builds a private bitmap, then the caller merges the words. */
typedef struct {D d;Flags flags;unsigned char *parts;U stride;} Fill;
static void fill_part(void *ctx,U l,U h,int id){
    Fill *j=ctx;Flags f=j->flags;
    if(id)f.p=j->parts+(id-1)*j->stride;
    for(U i=l;i<h;i++)fput(f,load32(j->d,(i+1)*4),1);
}
static void fill_bits(D d,Flags f,U end){
    if(end<=1)return;
    if(end>d.n/4)fail("index out of range");
    U n=end-1,stride=((f.n+511)/512)*64;
    int jobs=workers(n,most(262144,stride));
#ifdef NAMAK_SERIAL_BUILD
    jobs=1;
#endif
    unsigned char *tmp=NULL;
    if(jobs>1 && stride*(jobs-1)<=16777216)tmp=calloc(jobs-1,stride);
    if(!tmp){
        const unsigned char *p=d.p+4;
        for(U i=0;i<n;i++){
            uint32_t key;memcpy(&key,p+4*i,4);
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
            key=__builtin_bswap32(key);
#endif
            fput(f,key,1);
        }
        return;
    }
    Fill c={d,f,tmp,stride};
    schedule(fill_part,&c,n,jobs);
    for(int b=1;b<jobs;b++){
        unsigned char *q=tmp+(b-1)*stride;
        for(U k=0;k<(f.n+7)/8;k++)f.p[k]|=q[k];
    }
    free(tmp);
}

static Array borrow_region(Array a,U start,U n){
    if(start>a.n||n>a.n-start)fail("borrow out of range");
    return (Array){start?a.p+start:a.p,n};
}

/* A is a set, B a bag. Every successful speculative path checks its
   preconditions. Never assume externally supplied lists are sorted. */
#ifdef __AVX512BW__
static bool ascending(const unsigned char *p,U n,U limit){
    U i=1;
    if(!n)return true;
    for(;i+16<=n;i+=16){
        __m512i a=_mm512_loadu_si512(p+4*(i-1));
        __m512i b=_mm512_loadu_si512(p+4*i);
        if(_mm512_cmpge_epu32_mask(a,b))return false;
    }
    D d={p,n*4};
    for(;i<n;i++)if(load32(d,4*(i-1))>=load32(d,4*i))return false;
    return load32(d,4*(n-1))<limit;
}
static bool sparse_join(D a,D b,U domain,U *count,U *sum){
    U m=b.n/4,n=a.n/4;
    if(!ascending(a.p,n,domain)||!ascending(b.p,m,domain))return false;
    U j=0;
    for(U i=0;i<n&&j<m;i++){
        uint32_t x=load32(a,4*i);
        while(j+16<=m && load32(b,4*(j+15))<x)j+=16;
        if(j+16<=m){
            __m512i y=_mm512_loadu_si512(b.p+4*j);
            if(_mm512_cmpeq_epi32_mask(y,_mm512_set1_epi32(x))){++*count;*sum+=x;}
        }else{
            while(j<m && load32(b,4*j)<x)j++;
            if(j<m&&load32(b,4*j)==x){++*count;*sum+=x;}
        }
    }
    return true;
}
#endif
typedef struct {D a,b;U max;U part[MAX_JOBS][8];} RangeJoin;
static U pivot(D d,U x){
    U l=0,r=d.n/4;
    while(l<r){
        U mid=l+(r-l)/2;
        if(load32(d,4*mid)<x)l=mid+1;else r=mid;
    }
    return l;
}
static void partition_join(void *ctx,U l,U h,int id){
    RangeJoin *r=ctx;
    U a0=l?pivot(r->a,l):0,a1=h==r->max?r->a.n/4:pivot(r->a,h);
    U b0=l?pivot(r->b,l):0,b1=h==r->max?r->b.n/4:pivot(r->b,h);
    if(a0>a1||b0>b1)return;
    /* The partitions share identical endpoints, even on disordered input.
       Reject a misplaced key before accessing any worker-local storage. */
    /* Padding lets the last bitmap word start a full 16-word load. */
    unsigned char *table=calloc(((h-l+31)/32+15)*4,1);
    if(!table)return;
    U hits=0,sum=0;
    #pragma GCC unroll 4
    for(U i=a0;i<a1;i++){
        U x=load32(r->a,i*4)-l;
        if(x>=h-l)goto done;
        table[x>>3]|=1u<<(x&7);
    }
    U i=b0;
#if defined(__AVX512BW__) && !defined(NAMAK_NO_GATHER)
    /* An intersection is admitted only for domains <= 2^23. Accumulating
       256 keys per lane stays below INT32_MAX. Offset checks precede loads. */
    for(;i+16<=b1;){
        U stop=i+least(4096,b1-i);
        __m512i sums=_mm512_setzero_si512();
        for(;i+16<=stop;i+=16){
            __m512i keys=_mm512_loadu_si512(r->b.p+4*i);
            __m512i x=_mm512_sub_epi32(keys,_mm512_set1_epi32(l));
            if(_mm512_cmpge_epu32_mask(x,_mm512_set1_epi32(h-l)))goto done;
            __m512i slots=_mm512_srli_epi32(x,5),bits;
#ifndef NAMAK_FORCE_GATHER
            unsigned first=(unsigned)_mm_cvtsi128_si32(_mm512_castsi512_si128(slots));
            __m512i off=_mm512_sub_epi32(slots,_mm512_set1_epi32(first));
            if(!_mm512_cmpge_epu32_mask(off,_mm512_set1_epi32(16))){
                bits=_mm512_permutexvar_epi32(off,_mm512_loadu_si512(table+4*first));
            }else
#endif
            bits=_mm512_i32gather_epi32(slots,table,4);
            __m512i mask=_mm512_sllv_epi32(_mm512_set1_epi32(1),_mm512_and_si512(x,_mm512_set1_epi32(31)));
            __mmask16 hit=_mm512_test_epi32_mask(bits,mask);
            hits+=__builtin_popcount(hit);
            sums=_mm512_mask_add_epi32(sums,hit,sums,keys);
        }
        sum+=(U)_mm512_reduce_add_epi64(_mm512_add_epi64(_mm512_and_si512(sums,_mm512_set1_epi64(0xffffffffu)),_mm512_srli_epi64(sums,32)));
    }
#endif
    for(;i<b1;i++){
        U x=load32(r->b,i*4),y=x-l;
        if(y>=h-l)goto done;
        U ok=(table[y>>3]>>(y&7))&1;hits+=ok;sum+=ok*x;
    }
    r->part[id][0]=hits;r->part[id][1]=sum;r->part[id][2]=1;
done:
    free(table);
}
static void intersection(D d,U first,U domain,U *count,U *sum){
    if(first>d.n/4)fail("index out of range");
    if(first){
        D a=sub(d,4,4*first),b=sub(d,4*first,d.n);
#ifndef NAMAK_GENERIC_JOIN
#ifdef __AVX512BW__
        if(a.n<=b.n/16 && sparse_join(a,b,domain,count,sum))return;
#endif
        if(d.n>=2097152 && domain<=d.n && domain<=8388608){
            RangeJoin job={.a=a,.b=b,.max=domain};
            int jobs=workers(d.n,1048576);
            schedule(partition_join,&job,domain,jobs);
            U c=0,s=0;bool ok=true;
            for(int i=0;i<jobs;i++){
                c+=job.part[i][0];s+=job.part[i][1];ok &= job.part[i][2]!=0;
            }
            if(ok){*count=c;*sum=s;return;}
        }
#endif
    }
    Flags storage={0},f=make_flags(&storage,domain);
    fill_bits(d,f,first);probe_flags(d,first,f,count,sum);
    free(f.p);
}
