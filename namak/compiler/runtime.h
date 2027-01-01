#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#ifdef __linux__
#include <sched.h>
#endif

#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include <pthread.h>
#endif
#ifndef _WIN32
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#endif
#if defined(__AVX512BW__) || defined(__AVX2__)
#include <immintrin.h>
#endif
#ifdef __AVX512BW__
#include <cpuid.h>
/* AVX512BW is a target prerequisite here. Query optional subextensions
   directly so a freestanding compiler runtime need not supply cpu_model. */
static inline bool namak_ext(unsigned bit){
    unsigned a,b,c,d;
    return __get_cpuid_count(7,0,&a,&b,&c,&d) && ((c>>bit)&1);
}
#endif
typedef uint64_t U;
typedef struct {const unsigned char *p; U n;} D;
static int ac;
static char **av;
static D *files;
static void fail(const char *msg){fprintf(stderr,"error: %s\n",msg);exit(1);}
static inline U namak_checked_add(U a,U b){
    if(a>UINT64_MAX-b)fail("checked_add: u64 overflow");
    return a+b;
}
static inline U namak_checked_sub(U a,U b){
    if(a<b)fail("checked_sub: u64 overflow");
    return a-b;
}
static inline U namak_checked_mul(U a,U b){
    if(b && a>UINT64_MAX/b)fail("checked_mul: u64 overflow");
    return a*b;
}
static const char *arg(U i){
    if(i>=(U)ac)fail("missing argument");
    return av[i];
}
static U num(U i){
    const char *p=arg(i);
    if(!*p)fail("invalid number");
    U n=0;
    while(*p){
        unsigned c=(unsigned)(*p++-'0');
        if(c>9 || n>(UINT64_MAX-c)/10)fail("invalid number");
        n=10*n+c;
    }
    return n;
}
static D input(U i){
    const char *path=arg(i);
    static D small[4];
    if(!files){files=ac<=4?small:calloc((size_t)ac,sizeof(D));if(!files)fail("out of memory");}
    if(files[i].p)return files[i];
#ifndef _WIN32
    int fd=open(path,O_RDONLY);
    struct stat st;
    if(fd<0 || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size<0 ||
       (uintmax_t)st.st_size>PTRDIFF_MAX)fail("invalid input file");
    size_t n=(size_t)st.st_size;
    const unsigned char *p=(const unsigned char*)"";
    if(n){
#if defined(NAMAK_POPULATE) && defined(MAP_POPULATE)
        p=mmap(NULL,n,PROT_READ,MAP_PRIVATE|MAP_POPULATE,fd,0);
#elif defined(__linux__) && defined(MAP_POPULATE) && (defined(NAMAK_SHORT_LINEAR) || defined(NAMAK_BOUNDED_READ)) && !defined(NAMAK_NO_POPULATE)
        /* Modest sequential windows only. Avoid faulting in large files eagerly. */
        int flags=MAP_PRIVATE;
        #ifdef NAMAK_BOUNDED_READ
        if(n>=262144 && n<12582912)flags|=MAP_POPULATE;
#else
        if(n>=262144 && n<4194304)flags|=MAP_POPULATE;
#endif
        p=mmap(NULL,n,PROT_READ,flags,fd,0);
        if(p==MAP_FAILED && flags!=MAP_PRIVATE)p=mmap(NULL,n,PROT_READ,MAP_PRIVATE,fd,0);
#else
        p=mmap(NULL,n,PROT_READ,MAP_PRIVATE,fd,0);
#endif
        if(p==MAP_FAILED)fail("map failed");
#if defined(__linux__) && defined(MADV_SEQUENTIAL) && defined(NAMAK_LINEAR) && !defined(NAMAK_NO_HINT)
        if(n>=4194304)(void)madvise((void *)p,n,MADV_SEQUENTIAL);
#endif
    }
    close(fd);
#else
    HANDLE f=CreateFileA(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
    LARGE_INTEGER size;
    if(f==INVALID_HANDLE_VALUE || !GetFileSizeEx(f,&size) || size.QuadPart<0 ||
       (uint64_t)size.QuadPart>PTRDIFF_MAX)fail("invalid input file");
    size_t n=(size_t)size.QuadPart;
    const unsigned char *p=(const unsigned char*)"";
    if(n){
        HANDLE h=CreateFileMappingA(f,NULL,PAGE_READONLY,0,0,NULL);
        if(!h)fail("file mapping failed");
        p=(const unsigned char*)MapViewOfFile(h,FILE_MAP_READ,0,0,0);
        CloseHandle(h);
        if(!p)fail("map failed");
    }
    CloseHandle(f);
#endif
    return files[i]=(D){p,n};
}
static D sub(D d,U lo,U hi){
    if(lo>hi || hi>d.n)fail("slice out of range");
    return (D){d.p+lo,hi-lo};
}
static U at(D d,U i){if(i>=d.n)fail("index out of range");return d.p[i];}
static U divsafe(U v){if(!v)fail("division by zero");return v;}
static U least(U a,U b){return a<b?a:b;}
static U most(U a,U b){return a>b?a:b;}
/* Each packed pair consumes two decimal digits. No locale or format parsing. */
static inline size_t render_u64(char *dst,U n){
    static const char pairs[]="00010203040506070809101112131415161718192021222324252627282930313233343536373839404142434445464748495051525354555657585960616263646566676869707172737475767778798081828384858687888990919293949596979899";
    char digits[21];char *end=digits+21,*cur=end;
    *--cur='\n';
    while(n>=100){U q=n/100;cur-=2;memcpy(cur,pairs+2*(n-q*100),2);n=q;}
    if(n<10)*--cur=(char)('0'+n);
    else{cur-=2;memcpy(cur,pairs+2*n,2);}
    memcpy(dst,cur,(size_t)(end-cur));return (size_t)(end-cur);
}
static void output(U n){char dst[21];size_t count=render_u64(dst,n);fwrite(dst,1,count,stdout);}
static U scan(D d,U lo,U hi){
    if(lo>255 || hi<lo)return 0;
    if(hi>255)hi=255;
    if(lo==0 && hi==255)return d.n;
    U i=0, s=0;
#ifdef __AVX512BW__
    __m512i l=_mm512_set1_epi8((char)lo),h=_mm512_set1_epi8((char)hi);
    if(hi==lo){
        for(;i+64<=d.n;i+=64){
            __m512i v=_mm512_loadu_si512(d.p+i);
            s+=__builtin_popcountll(_mm512_cmpeq_epi8_mask(v,l));
        }
    } else if(hi==255){
        for(;i+64<=d.n;i+=64){
            __m512i v=_mm512_loadu_si512(d.p+i);
            s+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,l));
        }
    } else{
        for(;i+64<=d.n;i+=64){
            __m512i v=_mm512_loadu_si512(d.p+i);
            s+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,l)&_mm512_cmple_epu8_mask(v,h));
        }
    }
#elif defined(__AVX2__)
    /* An unsigned range becomes one wrapped subtraction and an unsigned min. */
    const __m256i base=_mm256_set1_epi8((char)lo);
    const __m256i width=_mm256_set1_epi8((char)(hi-lo));
    for(;i+32<=d.n;i+=32){
        const __m256i v=_mm256_loadu_si256((const __m256i*)(d.p+i));
        const __m256i x=_mm256_sub_epi8(v,base);
        const __m256i hits=hi==lo?_mm256_cmpeq_epi8(v,base):
            _mm256_cmpeq_epi8(_mm256_min_epu8(x,width),x);
        s+=__builtin_popcount((unsigned)_mm256_movemask_epi8(hits));
    }
#endif
    for(;i<d.n;i++)s+=(d.p[i]>=lo && d.p[i]<=hi);
    return s;
}
/* A batch of threshold counts on one immutable byte region. */
static void local_frequencies(D,U*);
static void batch(D data,D cuts,U *out,bool use_hist){
    if(use_hist){
        U h[256]={0};
        local_frequencies(data,h);
        for(int k=254;k>=0;k--)h[k]+=h[k+1];
        for(U j=0;j<cuts.n;j++)out[j]=h[cuts.p[j]];
        return;
    }
    U j=0;
#ifdef __AVX512BW__
    for(;j+8<=cuts.n;j+=8){
        __m512i c[8];U sums[8]={0};
        for(int b=0;b<8;b++)c[b]=_mm512_set1_epi8((char)cuts.p[j+b]);
        U i=0,zero_bytes=0;
        bool sparse=false;
        if(data.n>=65536 && cuts.n>=16){
            unsigned empty=0;
            for(unsigned k=0;k<48;k++)
                empty+=_mm512_test_epi64_mask(_mm512_loadu_si512(data.p+(data.n-64)*k/48),
                                               _mm512_loadu_si512(data.p+(data.n-64)*k/48))==0;
            /* Branchless comparison avoids a misprediction for each mixed
               block. Skip empty blocks only in predominantly empty inputs. */
            sparse=empty>=32;
        }

        if(sparse)for(;i+64<=data.n;i+=64){
            __m512i v=_mm512_loadu_si512(data.p+i);
            if(!_mm512_test_epi64_mask(v,v)){zero_bytes+=64;continue;}
            for(int b=0;b<8;b++)sums[b]+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,c[b]));
        }
        for(;i+64<=data.n;i+=64){
            __m512i v=_mm512_loadu_si512(data.p+i);
            for(int b=0;b<8;b++)sums[b]+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,c[b]));
        }
        for(int b=0;b<8;b++){
            for(U r=i;r<data.n;r++)sums[b]+=data.p[r]>=cuts.p[j+b];
            out[j+b]=sums[b]+(cuts.p[j+b]==0?zero_bytes:0);
        }
    }
    for(;j+4<=cuts.n;j+=4){
        __m512i c0=_mm512_set1_epi8((char)cuts.p[j]),c1=_mm512_set1_epi8((char)cuts.p[j+1]);
        __m512i c2=_mm512_set1_epi8((char)cuts.p[j+2]),c3=_mm512_set1_epi8((char)cuts.p[j+3]);
        U i=0,s0=0,s1=0,s2=0,s3=0;
        for(;i+64<=data.n;i+=64){
            __m512i v=_mm512_loadu_si512(data.p+i);
            s0+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,c0));
            s1+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,c1));
            s2+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,c2));
            s3+=__builtin_popcountll(_mm512_cmpge_epu8_mask(v,c3));
        }
        for(;i<data.n;i++){
            U v=data.p[i];
            s0+=v>=cuts.p[j];s1+=v>=cuts.p[j+1];s2+=v>=cuts.p[j+2];s3+=v>=cuts.p[j+3];
        }
        out[j]=s0;out[j+1]=s1;out[j+2]=s2;out[j+3]=s3;
    }
#endif
    for(;j<cuts.n;j++)out[j]=scan(data,cuts.p[j],255);
}

typedef struct {U *p,n;} Array;
static Array make_array(Array *slot,U n,U value){
    if(n>33554432 || n>SIZE_MAX/sizeof(U))fail("array too large");
#ifdef NAMAK_NO_REUSE
    free(slot->p);slot->p=NULL;slot->n=0;
#endif
    if(n>slot->n || (slot->n>131072 && n<slot->n/8)){
        /* Bounded geometric growth for gradually growing scratch arrays. */
        U cap=n;
        if(n>slot->n && slot->n>=64 && slot->n<1048576)
            cap=most(n,slot->n+slot->n/2);
        U *p=realloc(slot->p,(size_t)(cap?cap:1)*sizeof(U));
        if(!p)fail("array allocation failed");
        slot->p=p;slot->n=cap;
    }
    if(!value && n)memset(slot->p,0,(size_t)n*sizeof(U));
    else for(U i=0;i<n;i++)slot->p[i]=value;
    return (Array){slot->p,n};
}
static U getval(Array a,U i){if(i>=a.n)fail("index out of range");return a.p[i];}
static void setval(Array a,U i,U v){if(i>=a.n)fail("index out of range");a.p[i]=v;}
static bool starts(D a,D b){return a.n>=b.n && (!b.n || !memcmp(a.p,b.p,(size_t)b.n));}
static bool equal(D a,D b){return a.n==b.n && starts(a,b);}
static void printstr(D s){fwrite(s.p,1,(size_t)s.n,stdout);putchar('\n');}
static double nonzero(double x){if(x==0.0)fail("division by zero");return x;}
static double finite_result(double x){if(!isfinite(x))fail("nonfinite result");return x;}

/* Bounded fork/join with the caller participating. */
#define MAX_JOBS 64
typedef void (*RangeFn)(void *,U,U,int);
typedef struct {
    RangeFn fn;
    void *ctx;
    U start,stop;
    int id;
} Task;
static void run_task(Task *t){t->fn(t->ctx,t->start,t->stop,t->id);}
#ifdef _WIN32
#ifndef NAMAK_FRESH
typedef PTP_WORK Thread;
static void CALLBACK pool_function(PTP_CALLBACK_INSTANCE caller,void *p,PTP_WORK w){run_task(p);}
static bool spawn(Thread *t,Task *j){
    *t=CreateThreadpoolWork(pool_function,j,NULL);
    if(!*t)return false;
    SubmitThreadpoolWork(*t);
    return true;
}
static void join(Thread t){WaitForThreadpoolWorkCallbacks(t,FALSE);CloseThreadpoolWork(t);}
#else
typedef HANDLE Thread;
static DWORD WINAPI worker(LPVOID v){run_task((Task*)v);return 0;}
static bool spawn(Thread *t,Task *j){*t=CreateThread(NULL,0,worker,j,0,NULL);return *t!=NULL;}
static void join(Thread t){if(WaitForSingleObject(t,INFINITE)!=WAIT_OBJECT_0)fail("join failed");CloseHandle(t);}
#endif
static int available(void){
    DWORD_PTR proc,system;
    if(!GetProcessAffinityMask(GetCurrentProcess(),&proc,&system))return 1;
    int n=0;while(proc){n++;proc&=proc-1;}return n?n:1;
}
#else
typedef pthread_t Thread;
static void *worker(void *v){run_task(v);return NULL;}
static bool spawn(Thread *t,Task *j){return pthread_create(t,NULL,worker,j)==0;}
static void join(Thread t){if(pthread_join(t,NULL))fail("join failed");}
static int available(void){
#ifdef __linux__
    cpu_set_t mask;
    if(!sched_getaffinity(0,sizeof(mask),&mask))return CPU_COUNT(&mask);
#endif
    long n=sysconf(_SC_NPROCESSORS_ONLN);return n>0?(int)n:1;
}
#endif
static int workers(U size,U grain){
    if(size<2*grain)return 1;
    int n=available();
    const char *cfg=getenv("NAMAK_THREADS");
    if(cfg && *cfg){
        char *end;
        long requested=strtol(cfg,&end,10);
        if(!*end && requested>0 && requested<n)n=(int)requested;
    }
    if(n>MAX_JOBS)n=MAX_JOBS;
    if(n<1)n=1;
    return size/grain<(U)n?(int)(size/grain):n;
}
static int worker_count(U n,U q){return workers(n,q>=4?1048576:4194304);}
#if !defined(_WIN32) && !defined(NAMAK_FRESH)
static pthread_mutex_t owner=PTHREAD_MUTEX_INITIALIZER,lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ready=PTHREAD_COND_INITIALIZER,done=PTHREAD_COND_INITIALIZER;
static Thread threads[MAX_JOBS];
static Task slots[MAX_JOBS];
static int pool_size,pending;
static bool stopping;
static void *serve(void *p){
    Task *slot=p;
    pthread_mutex_lock(&lock);
    for(;;){
        while(!slot->fn && !stopping)pthread_cond_wait(&ready,&lock);
        if(stopping)break;
        pthread_mutex_unlock(&lock);
        run_task(slot);
        pthread_mutex_lock(&lock);
        slot->fn=NULL;
        if(!--pending)pthread_cond_signal(&done);
    }
    pthread_mutex_unlock(&lock);
    return NULL;
}
static void shutdown_pool(void){
    /* exit() can run here from a failed task while schedule owns this mutex.
       The process is already exiting. Never wait for the failing task itself. */
    if(pthread_mutex_trylock(&owner))return;
    pthread_mutex_lock(&lock);
    stopping=true;
    pthread_cond_broadcast(&ready);
    pthread_mutex_unlock(&lock);
    for(int i=1;i<=pool_size;i++)join(threads[i]);
    pthread_mutex_unlock(&owner);
}
static void schedule(RangeFn fn,void *ctx,U n,int count){
    if(count==1){fn(ctx,0,n,0);return;}
    U step=n/(U)count;
    if(step>=4096)step&=~UINT64_C(63);
    if(pthread_mutex_trylock(&owner)){
        for(int k=0;k<count;k++)fn(ctx,step*k,k==count-1?n:step*(k+1),k);
        return;
    }
    pthread_mutex_lock(&lock);
    while(pool_size<count-1){
        int i=pool_size+1;
        if(pthread_create(&threads[i],NULL,serve,&slots[i]))break;
        if(!pool_size)atexit(shutdown_pool);
        pool_size++;
    }
    int m=pool_size<count-1?pool_size:count-1;
    pending=m;
    for(int k=1;k<=m;k++)slots[k]=(Task){fn,ctx,step*k,k==count-1?n:step*(k+1),k};
    pthread_cond_broadcast(&ready);
    pthread_mutex_unlock(&lock);
    fn(ctx,0,step,0);
    for(int k=m+1;k<count;k++)fn(ctx,step*k,k==count-1?n:step*(k+1),k);
    pthread_mutex_lock(&lock);
    while(pending)pthread_cond_wait(&done,&lock);
    pthread_mutex_unlock(&lock);
    pthread_mutex_unlock(&owner);
}
#else
static void schedule(RangeFn fn,void *ctx,U n,int count){
    if(count==1){fn(ctx,0,n,0);return;}
    Task tasks[MAX_JOBS];Thread ids[MAX_JOBS];bool active[MAX_JOBS]={0};
    U step=n/(U)count;
    if(step>=4096)step&=~UINT64_C(63);
    for(int k=1;k<count;k++){
        tasks[k]=(Task){fn,ctx,step*k,(k==count-1?n:step*(k+1)),k};
        active[k]=spawn(ids+k,tasks+k);
    }
    fn(ctx,0,step,0);
    for(int k=1;k<count;k++){
        if(active[k])join(ids[k]);else run_task(tasks+k);
    }
}
#endif
typedef struct { D data,cuts; U lo,hi; bool hist; U *partial;U stride; } BatchJob;
static void part(void *ptr,U l,U h,int k){
    BatchJob *j=ptr;
    D d={j->data.p+l,h-l};
    U *out=j->partial+j->stride*k;
    if(j->cuts.n)batch(d,j->cuts,out,j->hist);
    else out[0]=scan(d,j->lo,j->hi);
}
static void parallel(D d,D cuts,U lo,U hi,bool hist,U *out,int count){
    U width=cuts.n?cuts.n:1;
    U stride=(width+7)&~UINT64_C(7);
    U temp[512], *p=(stride*count<=512)?temp:malloc(sizeof(U)*stride*count);
    if(!p){if(cuts.n)batch(d,cuts,out,hist);else *out=scan(d,lo,hi);return;}
    BatchJob job={d,cuts,lo,hi,hist,p,stride};
    schedule(part,&job,d.n,count);
    for(U j=0;j<width;j++){
        U sum=0;
        for(int k=0;k<count;k++)sum+=p[k*stride+j];
        out[j]=sum;
    }
    if(p!=temp)free(p);
}
/* Independent 256 KiB blocks. Each worker first drains its stripe, then
   steals unclaimed blocks from peers. Only the owner writes each result. */
typedef struct { _Alignas(64) U cursor,end,sum; } NamakStripe;
typedef struct {D d;U lo,hi;int count;NamakStripe lanes[MAX_JOBS];} NamakSteal;
static void steal_scan(void *ctx,U unused,U ignored,int id){
    NamakSteal *j=ctx;U total=0;
    for(int a=0;a<j->count;a++){
        NamakStripe *s=&j->lanes[(id+a)%j->count];
        for(;;){
            U b=__atomic_fetch_add(&s->cursor,1,__ATOMIC_RELAXED);
            if(b>=s->end)break;
            U start=b*262144;
            total+=scan((D){j->d.p+start,least(j->d.n-start,262144)},j->lo,j->hi);
        }
    }
    j->lanes[id].sum=total;
}
static U interval(D d,U lo,U hi){
    if(lo>255 || hi<lo)return 0;
    if(lo==0 && hi>=255)return d.n;
    int count=worker_count(d.n,1);
    if(count==1)return scan(d,lo,hi);
    if(d.n>=16777216 && !getenv("NAMAK_STATIC_SCAN")){
        NamakSteal j={.d=d,.lo=lo,.hi=hi,.count=count};
        U blocks=d.n/262144+(d.n%262144!=0);
        for(int i=0;i<count;i++){
            j.lanes[i].cursor=blocks*i/count;
            j.lanes[i].end=blocks*(i+1)/count;
        }
        schedule(steal_scan,&j,count,count);
        U total=0;for(int i=0;i<count;i++)total+=j.lanes[i].sum;
        return total;
    }
    U out;
    parallel(d,(D){NULL,0},lo,hi,false,&out,count);
    return out;
}
static bool choose_hist(D d,U q){
    if(d.n<4096)return false;
#ifndef __AVX512BW__
    return q>=6;
#endif
    if(q<28)return false;
    if(q>=64)return true;
    /* Irregular fixed offsets avoid locking onto repeated row boundaries. Cost estimate only. */
    unsigned repeated=0;
    static const uint16_t offsets[12]={15736,11889,10775,13749,26205,55253,
                                       10398,36606,26651,45990,7691,46920};
    for(U k=0;k<12;k++){
        const unsigned char *v=d.p+((U)offsets[k]*(d.n-64)/65536);
        for(int i=1;i<64;i++)repeated+=(v[i]==v[i-1]);
    }
    return repeated<(q>=40?680:480);
}
static void reports(D data,D cuts){
    for(U pos=0;pos<cuts.n;pos+=256){
        D group={cuts.p+pos,least(256,cuts.n-pos)};
        bool hist=choose_hist(data,group.n);
        int count=worker_count(data.n,group.n);
        U out[256];
        if(count==1)batch(data,group,out,hist);
        else parallel(data,group,0,0,hist,out,count);
        for(U j=0;j<group.n;j++)output(out[j]);
    }
}
static U seek_byte(D data,U from,U value){
    if(from>=data.n)return from;
    if(value>255)return data.n;
    const unsigned char *p=memchr(data.p+from,(int)value,(size_t)(data.n-from));
    return p?(U)(p-data.p):data.n;
}
static void cached_fields(D d,U *i,U *col,U goal,U key,U end,U *start,U *found){
#ifdef __AVX512BW__
    if(*i<d.n && d.n-*i>=64 && key<=255 && *col<goal && goal-*col<=8){
        __m512i v=_mm512_loadu_si512(d.p+*i);
        U mask=_mm512_cmpeq_epi8_mask(v,_mm512_set1_epi8((char)key));
        U pos=*i;
        if(start){
            *start=pos;
            U fins=_mm512_cmpeq_epi8_mask(v,_mm512_set1_epi8((char)end));
            if(fins)*found=pos+__builtin_ctzll(fins);
            else if(d.n-pos>=128){
                U next=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(d.p+pos+64),_mm512_set1_epi8((char)end));
                *found=next?pos+64+__builtin_ctzll(next):seek_byte(d,pos+128,end);
            }else *found=seek_byte(d,pos+64,end);
        }
        if(goal-*col==2 && (mask&(mask-1))){
            *i=pos+1+__builtin_ctzll(mask&(mask-1));
            *col=goal;return;
        }
        while(mask && *col<goal){
            *i=pos+1+__builtin_ctzll(mask);++*col;mask&=mask-1;
        }
        if(*col<goal)*i=pos+64;
    }
#endif
    while(*i<d.n && *col<goal){
        *i=seek_byte(d,*i,key);
        if(*i<d.n){++*i;++*col;}
    }
}
static void fields(D d,U *i,U *col,U goal,U key){cached_fields(d,i,col,goal,key,0,NULL,NULL);}
/* Narrow storage for local arrays with statically bounded writes. */
typedef struct {uint8_t *p; U n;} Narrow8;
static Narrow8 narrow_array8(Narrow8 *slot,U n,U base){
    if(n>33554432)fail("array too large");
    if(n>slot->n || (slot->n>1048576 && n<slot->n/8)){
        uint8_t *p=realloc(slot->p,n?n*sizeof(*p):1);
        if(!p)fail("allocation failed");
        *slot=(Narrow8){p,n};
    }
    for(U i=0;i<n;i++)slot->p[i]=base;
    return (Narrow8){slot->p,n};
}
static U nget8(Narrow8 a,U i){if(i>=a.n)fail("index out of range");return a.p[i];}
static void nset8(Narrow8 a,U i,U v){if(i>=a.n)fail("index out of range");a.p[i]=(uint8_t)v;}
typedef struct {uint16_t *p; U n;} Narrow16;
static Narrow16 narrow_array16(Narrow16 *slot,U n,U base){
    if(n>33554432)fail("array too large");
    if(n>slot->n || (slot->n>1048576 && n<slot->n/8)){
        uint16_t *p=realloc(slot->p,n?n*sizeof(*p):1);
        if(!p)fail("allocation failed");
        *slot=(Narrow16){p,n};
    }
    for(U i=0;i<n;i++)slot->p[i]=base;
    return (Narrow16){slot->p,n};
}
static U nget16(Narrow16 a,U i){if(i>=a.n)fail("index out of range");return a.p[i];}
static void nset16(Narrow16 a,U i,U v){if(i>=a.n)fail("index out of range");a.p[i]=(uint16_t)v;}
typedef struct {uint32_t *p; U n;} Narrow32;
static Narrow32 narrow_array32(Narrow32 *slot,U n,U base){
    if(n>33554432)fail("array too large");
    if(n>slot->n || (slot->n>1048576 && n<slot->n/8)){
        uint32_t *p=realloc(slot->p,n?n*sizeof(*p):1);
        if(!p)fail("allocation failed");
        *slot=(Narrow32){p,n};
    }
    for(U i=0;i<n;i++)slot->p[i]=base;
    return (Narrow32){slot->p,n};
}
static U nget32(Narrow32 a,U i){if(i>=a.n)fail("index out of range");return a.p[i];}
static void nset32(Narrow32 a,U i,U v){if(i>=a.n)fail("index out of range");a.p[i]=(uint32_t)v;}
typedef struct {D d;U sep,col,scale; U row[MAX_JOBS][8];} Csv;
static void csv_part(void *p,U l,U h,int id){
    Csv *j=p;
    U out[5]={0};
    const unsigned char *a=j->d.p;U n=j->d.n;
    /* Each record belongs to the partition holding its first byte. */
    if(l && a[l-1]!=10){l=seek_byte(j->d,l,10);if(l<n)l++;}
    while(l<h){
#ifdef __AVX512BW__
        /* A bounded window can find multiple field boundaries with one load.
           Only accept a candidate when all selected separators precede LF. */
        if(n-l>=64 && j->col<8 && j->scale==3){
            __m512i buf=_mm512_loadu_si512(a+l);
            U mask=_mm512_cmpeq_epi8_mask(buf,_mm512_set1_epi8((char)j->sep));
            U lf=_mm512_cmpeq_epi8_mask(buf,_mm512_set1_epi8(10));
            if(lf)mask&=(lf&-lf)-1;
            U skip=0;
            for(U col=0;col<j->col && mask;col++){
                skip=1+__builtin_ctzll(mask);
                mask&=mask-1;
            }
            if(mask){
                const unsigned char *x=a+l+skip;
                U len=__builtin_ctzll(mask)-skip;
                if(!len || (len==1 && *x=='?'))out[1]++;
                else if((len==5 || len==6) && x[len-4]=='.'){
                    unsigned first=x[0]-'0',last=x[len-5]-'0';
                    unsigned h=x[len-3]-'0',t=x[len-2]-'0',v=x[len-1]-'0';
                    if(first>9||last>9||h>9||t>9||v>9){j->row[id][4]=1;return;}
                    U value=(len==6?10000*first:0)+1000*last+100*h+10*t+v;
                    out[0]++;out[2]+=value;out[3]=most(out[3],value);
                }else goto generic_row;
                if(lf)l+=1+__builtin_ctzll(lf);
                else l=seek_byte(j->d,l+64,10)+1;
                continue;
            }
        }
        generic_row: ;
#endif
        U end=seek_byte(j->d,l,10);
        U limit=end;
        if(limit>l && a[limit-1]==13)limit--;
        const unsigned char *field=a+l,*stop=a+limit;
        for(U c=0;c<j->col;c++){
            const unsigned char *sep=memchr(field,(int)j->sep,(size_t)(stop-field));
            if(!sep){j->row[id][4]=1;return;}
            field=sep+1;
        }
        const unsigned char *next=memchr(field,(int)j->sep,(size_t)(stop-field));
        if(next)stop=next;
        if(stop==field || (stop==field+1 && *field=='?'))out[1]++;
        else{
            U x=0,digits=0,frac=0;bool dot=false;
            for(;field<stop;field++){
                if(*field=='.' && !dot && digits && j->scale){dot=true;continue;}
                unsigned digit=(unsigned)(*field-'0');
                if(digit>9 || x>(UINT64_MAX-digit)/10){j->row[id][4]=1;return;}
                x=x*10+digit;digits++;
                if(dot)frac++;
            }
            if(!digits || frac!=j->scale){j->row[id][4]=1;return;}
            out[0]++;out[2]+=x;out[3]=most(x,out[3]);
        }
        l=end+1;
    }
    memcpy(j->row[id],out,sizeof(out));
}
static Array column_stats(Array *slot,D d,U sep,U col,U scale){
    if(sep>255 || sep==10 || sep==13 || scale>18)fail("invalid column settings");
    U start=seek_byte(d,0,10);
    if(start<d.n)start++;
    Csv job={sub(d,start,d.n),sep,col,scale,{{0}}};
    int count=workers(job.d.n,2097152);
    schedule(csv_part,&job,job.d.n,count);
    Array a=make_array(slot,4,0);
    for(int i=0;i<count;i++){
        U *r=job.row[i];if(r[4])fail("invalid decimal column");
        a.p[0]+=r[0];a.p[1]+=r[1];a.p[2]+=r[2];a.p[3]=most(a.p[3],r[3]);
    }
    return a;
}
typedef struct {const unsigned char *bytes;const U *words;const uint16_t *half;const uint32_t *full;U base,v[16],sums[8*MAX_JOBS];} Reduction;
static U reduce_range(RangeFn fn,Reduction *ctx,U n){
    int count=workers(n,1048576);
    schedule(fn,ctx,n,count);
    U total=0;
    for(int i=0;i<count;i++)total+=ctx->sums[8*i];
    return total;
}
typedef struct {D d;const unsigned char *table,*upper;U sums[MAX_JOBS*8];} Lookup;
#ifdef __AVX512BW__
typedef struct {__m512i a,b,c,d;} BytePlane;
static inline BytePlane read_plane(const unsigned char *p){
    return (BytePlane){_mm512_loadu_si512(p),_mm512_loadu_si512(p+64),
                       _mm512_loadu_si512(p+128),_mm512_loadu_si512(p+192)};
}
__attribute__((target("avx512vbmi"),always_inline))
static inline __m512i map_plane(BytePlane t,__m512i x){
    __m512i l=_mm512_permutex2var_epi8(t.a,x,t.b),h=_mm512_permutex2var_epi8(t.c,x,t.d);
    return _mm512_sad_epu8(_mm512_mask_blend_epi8(_mm512_movepi8_mask(x),l,h),_mm512_setzero_si512());
}
__attribute__((target("avx512vbmi")))
static U plane_sum(const Lookup *job,U lo,U end){
    BytePlane t=read_plane(job->table);
    __m512i a=_mm512_setzero_si512(),b=a;
    if(job->upper){
        BytePlane u=read_plane(job->upper);
        #pragma GCC unroll 4
        for(;lo<end;lo+=64){
            __m512i x=_mm512_loadu_si512(job->d.p+lo);
            a=_mm512_add_epi64(a,map_plane(t,x));
            b=_mm512_add_epi64(b,map_plane(u,x));
        }
        a=_mm512_add_epi64(a,_mm512_slli_epi64(b,8));
    }else{
        #pragma GCC unroll 4
        for(;lo<end;lo+=64)a=_mm512_add_epi64(a,map_plane(t,_mm512_loadu_si512(job->d.p+lo)));
    }
    return (U)_mm512_reduce_add_epi64(a);
}
#endif
static void lookup_work(void *ptr,U lo,U hi,int k){
    Lookup *job=ptr;U total=0;
#ifdef __AVX512BW__
    if(hi-lo>=256 && namak_ext(1)){
        U end=hi-((hi-lo)%64);total=plane_sum(job,lo,end);lo=end;
    }
#elif defined(__AVX2__)
    /* Validate the full table before specializing a chunk. These paths handle
       arbitrary pairs of disjoint byte intervals and nonnegative quadratics. */
    if(hi-lo>=4096 && !job->upper){
        int l[2],h[2],groups=0;
        for(int i=0;i<256;i++){
            if(job->table[i]>1){groups=3;break;}
            if(!job->table[i])continue;
            if(!i||!job->table[i-1]){
                if(groups==2){groups++;break;}
                l[groups++]=i;
            }
            h[groups-1]=i;
        }
        if(groups==2){
            __m256i a=_mm256_set1_epi8((char)l[0]),b=_mm256_set1_epi8((char)l[1]);
            __m256i w=_mm256_set1_epi8((char)(h[0]-l[0])),z=_mm256_set1_epi8((char)(h[1]-l[1]));
            for(;lo+32<=hi;lo+=32){
                __m256i x=_mm256_loadu_si256((const __m256i*)(job->d.p+lo));
                __m256i u=_mm256_sub_epi8(x,a),v=_mm256_sub_epi8(x,b);
                __m256i hit=_mm256_or_si256(_mm256_cmpeq_epi8(u,_mm256_min_epu8(u,w)),_mm256_cmpeq_epi8(v,_mm256_min_epu8(v,z)));
                total+=__builtin_popcount((unsigned)_mm256_movemask_epi8(hit));
            }
        }
    }
    if(hi-lo>=4096 && job->upper){
        int64_t c=job->table[0]+256*job->upper[0];
        int64_t d=job->table[1]+256*job->upper[1]-c;
        int64_t a=(job->table[2]+256*job->upper[2]-c-2*d)/2,b=d-a;
        bool ok=a>=0 && b>=0;
        for(int i=0;i<256 && ok;i++)
            ok=a*i*i+b*i+c==job->table[i]+256*job->upper[i];
        if(ok){
            U begin=lo,linear=0,squares=0;
            while(lo+16<=hi){
                U end=lo+least(hi-lo,262144);
                __m256i ss=_mm256_setzero_si256(),sum=ss;
                /* At most 16384 pairs of 255^2 per signed lane before flushing. */
                for(;lo+16<=end;lo+=16){
                    __m128i bytes=_mm_loadu_si128((const __m128i*)(job->d.p+lo));
                    __m256i x=_mm256_cvtepu8_epi16(bytes);
                    ss=_mm256_add_epi32(ss,_mm256_madd_epi16(x,x));
                    if(b)sum=_mm256_add_epi32(sum,_mm256_madd_epi16(x,_mm256_set1_epi16(1)));
                }
                uint32_t terms[8],xs[8];memcpy(terms,&ss,32);memcpy(xs,&sum,32);
                for(int i=0;i<8;i++){squares+=terms[i];linear+=xs[i];}
            }
            total+=(U)a*squares+(U)b*linear+(U)c*(lo-begin);
        }
    }
#endif
    for(U i=lo;i<hi;i++){
        unsigned char x=job->d.p[i];total+=job->table[x];
        if(job->upper)total+=(U)job->upper[x]<<8;
    }
    job->sums[k*8]=total;
}
static U lookup_sum(D d,const unsigned char *table,const unsigned char *upper){
    Lookup job={d,table,upper,{0}};
    int n=workers(d.n,2097152);
    schedule(lookup_work,&job,d.n,n);
    U result=0;for(int k=0;k<n;k++)result+=job.sums[8*k];
    return result;
}
static U lookup_count(D d,const unsigned char *table){return lookup_sum(d,table,NULL);}

typedef struct {D data;U part[MAX_JOBS][8];} Fusion;
typedef struct {D data; U base,part[MAX_JOBS][8];} Partitions;

/* 0.5.0. Keep each group of counters in a disjoint worker slice. */
typedef struct {D data;U *out;} Group;
static void group_run(D d,U *out,U stride,RangeFn fn){
    U rows=d.n/stride;
    /* Smaller private counter banks fit in L1. Split byte histograms
       earlier so medium buffers can use the available cores. */
    int n=workers(d.n,stride==1?1048576:4194304);
    Group g={d,out};
    if(n==1){fn(&g,0,rows,0);return;}
    _Alignas(64) U local[4*256];
    U *space=n<=4?memset(local,0,n*256*sizeof(U)):calloc((size_t)n*256,sizeof(U));
    if(!space){fn(&g,0,rows,0);return;}
    g.out=space;schedule(fn,&g,rows,n);
    for(int k=0;k<n;k++)for(int b=0;b<256;b++)out[b]+=space[k*256+b];
    if(n>4)free(space);
}
#if defined(__AVX512BW__) && !defined(NAMAK_NO_COMPACT)
__attribute__((target("avx512vbmi2")))
static void compact_hist(const unsigned char *p,U n,U *out){
    uint32_t h[4][256]={{0}};
    unsigned char buf[4096];
    const U tile=n>=4194304?2048:4096;
    while(n>=64){
        U block=least(tile,n)&~UINT64_C(63);
        unsigned used=0;
        /* Split the store dependency chain and count both half-blocks in place. */
        unsigned second=0;
        for(U i=0;i+128<=block;i+=128){
            __m512i x=_mm512_loadu_si512(p+i),y=_mm512_loadu_si512(p+i+64);
            U m=_mm512_cmpneq_epi8_mask(x,_mm512_setzero_si512());
            U n2=_mm512_cmpneq_epi8_mask(y,_mm512_setzero_si512());
            _mm512_storeu_si512(buf+used,_mm512_maskz_compress_epi8(m,x));
            _mm512_storeu_si512(buf+tile/2+second,_mm512_maskz_compress_epi8(n2,y));
            used+=__builtin_popcountll(m);second+=__builtin_popcountll(n2);
        }
        if(block&64){for(U i=block-64;i<block;i++)out[p[i]]++;}
        out[0]+=(block&~UINT64_C(127))-used-second;
        for(unsigned part=0;part<2;part++){
            unsigned size=part?second:used;
            unsigned char *q=buf+(tile/2)*part;
            unsigned i=0;
            for(;i+4<=size;i+=4){
                h[0][q[i]]++;h[1][q[i+1]]++;h[2][q[i+2]]++;h[3][q[i+3]]++;
            }
            for(;i<size;i++)h[0][q[i]]++;
        }
        p+=block;n-=block;
    }
    for(U i=0;i<n;i++)out[p[i]]++;
    for(int i=0;i<256;i++)out[i]+=(U)h[0][i]+h[1][i]+h[2][i]+h[3][i];
}
#endif
static void freq_chunk(void *ptr,U start,U end,int worker_id){
    Group *g=ptr;U *out=g->out+256*worker_id;
    const unsigned char *p=g->data.p;
    while(start<end){
        U limit=start+least(end-start,UINT32_MAX);
        /* Check sparsity before choosing a path. Every skipped block has an exact zero test. */
#ifdef __AVX512BW__
        if(limit-start>=65536){
            U zeros=0;
            for(int j=0;j<12;j++){
                __m512i probe=_mm512_loadu_si512(p+start+(limit-start-64)*j/12);
                zeros+=__builtin_popcountll(_mm512_cmpeq_epi8_mask(probe,_mm512_setzero_si512()));
            }
#ifndef NAMAK_NO_COMPACT
            if(zeros>265 && namak_ext(6)){
                compact_hist(p+start,limit-start,out);start=limit;continue;
            }
#endif
            if(zeros>420){
                uint32_t t[4][256]={{0}};
                U nonzero=0,base=start;
                for(;start+64<=limit;start+=64){
                    __m512i v=_mm512_loadu_si512(p+start);
                    U mask=_mm512_cmpneq_epi8_mask(v,_mm512_setzero_si512());
                    nonzero+=__builtin_popcountll(mask);
                    while(mask){unsigned b=__builtin_ctzll(mask);t[b&3][p[start+b]]++;mask&=mask-1;}
                }
                out[0]+=start-base-nonzero;
                for(int j=0;j<256;j++)out[j]+=t[0][j]+t[1][j]+t[2][j]+t[3][j];
                for(;start<limit;start++)out[p[start]]++;
                continue;
            }
        }
#endif
        uint32_t h[4][256]={{0}};
        for(;start+4<=limit;start+=4){
            h[0][p[start]]++;h[1][p[start+1]]++;
            h[2][p[start+2]]++;h[3][p[start+3]]++;
        }
        for(;start<limit;start++)h[0][p[start]]++;
        for(int i=0;i<256;i++)out[i]+=h[0][i]+h[1][i]+h[2][i]+h[3][i];
    }
}
static void local_frequencies(D d,U *out){Group g={d,out};freq_chunk(&g,0,d.n,0);}
static void frequencies(D d,U *out){group_run(d,out,1,freq_chunk);}

typedef struct {D d;unsigned char needle,lo,hi,extra;bool initial;
#ifdef NAMAK_SERVICE
    U part[1][8];
#else
    U part[MAX_JOBS][8];
#endif
} Runs;
static inline bool inside(Runs *j,unsigned char c){return (c>=j->lo && c<=j->hi)||c==j->extra;}
static void run_chunk(void *ptr,U l,U h,int k){
    Runs *j=ptr; const unsigned char *p=j->d.p;
    U hits=0,edges=0,prev=l?inside(j,p[l-1]):j->initial;
#ifdef __AVX512BW__
    __m512i a=_mm512_set1_epi8(j->lo),b=_mm512_set1_epi8(j->hi-j->lo);
    __m512i c=_mm512_set1_epi8(j->extra),d=_mm512_set1_epi8(j->needle);
#pragma GCC unroll 8
    for(;l+64<=h;l+=64){
        if(h-l>4096)__builtin_prefetch(p+l+4096,0,0);
        __m512i v=_mm512_loadu_si512(p+l);
        U mask=_mm512_cmple_epu8_mask(_mm512_sub_epi8(v,a),b)|_mm512_cmpeq_epi8_mask(v,c);
        hits+=__builtin_popcountll(_mm512_cmpeq_epi8_mask(v,d));
        edges+=__builtin_popcountll(~mask&((mask<<1)|prev));
        prev=mask>>63;
    }
#elif defined(__AVX2__)
    __m256i a=_mm256_set1_epi8(j->lo),b=_mm256_set1_epi8(j->hi);
    __m256i c=_mm256_set1_epi8(j->extra),d=_mm256_set1_epi8(j->needle);
    for(;l+32<=h;l+=32){
        __m256i v=_mm256_loadu_si256((const __m256i*)(p+l));
        __m256i clamp=_mm256_max_epu8(a,_mm256_min_epu8(v,b));
        uint32_t mask=_mm256_movemask_epi8(_mm256_or_si256(_mm256_cmpeq_epi8(v,clamp),_mm256_cmpeq_epi8(v,c)));
        hits+=__builtin_popcount((unsigned)_mm256_movemask_epi8(_mm256_cmpeq_epi8(v,d)));
        edges+=__builtin_popcount(~mask&((mask<<1)|(uint32_t)prev));
        prev=mask>>31;
    }
#endif
    for(;l<h;l++){bool curr=inside(j,p[l]);hits+=p[l]==j->needle;edges+=prev&&!curr;prev=curr;}
    j->part[k][0]=hits;j->part[k][1]=edges;
}
static void transitions(D d,int needle,int lo,int hi,int extra,U *hits,U *edges,bool *prev){
    if(!d.n)return;
    Runs j={d,needle,lo,hi,extra,*prev,{{0}}};
#ifdef NAMAK_SERVICE
    /* The service already schedules requests. Do not link a second pool
       for transition scans in its bounded handlers. */
    int n=1;run_chunk(&j,0,d.n,0);
#else
    int n=workers(d.n,2097152);schedule(run_chunk,&j,d.n,n);
#endif
    for(int k=0;k<n;k++){*hits+=j.part[k][0];*edges+=j.part[k][1];}
    *prev=inside(&j,d.p[d.n-1]);
}
static void decimal_scan(D d,U *cursor,U *acc,U sep){
    U i=*cursor,v=*acc;if(i>=d.n)return;const unsigned char *p=d.p+i;
    /* Test the entire digit range once on common positive decimal fields.
       Preserve the permissive scalar fallback for arbitrary source bytes. */
    if(d.n-i>=6 && p[1]=='.' && p[5]==sep && (sep<48||sep>57) && sep!=46){
        unsigned a=p[0]-48u,x=p[2]-48u,y=p[3]-48u,z=p[4]-48u;
        if((a<10)&(x<10)&(y<10)&(z<10)){
            *acc=v*10000+(a*10+x)*100+(y*10+z);
            *cursor=i+5;return;
        }
    }
    if(d.n-i>=7 && (sep<48||sep>57) && sep!=46){
        unsigned n=p[1]==46?1:2;
        const unsigned char *q=p+n+1;
        unsigned a=p[0]-48u,b=n==1?0:p[1]-48u,x=q[0]-48u,y=q[1]-48u,z=q[2]-48u;
        if((p[n]==46)&(q[3]==sep)&(a<10)&(b<10)&(x<10)&(y<10)&(z<10)){
            *acc=((v*10+a)*(n==2?10:1)+b)*1000+x*100+y*10+z;
            *cursor=i+n+4;return;
        }
    }
    if(i<=d.n && d.n-i>=6 && p[5]==sep && p[1]=='.' &&
       p[0]!=sep && p[2]!=sep && p[3]!=sep && p[4]!=sep &&
       p[0]!='.' && p[2]!='.' && p[3]!='.' && p[4]!='.'){
        v=v*10000+((U)p[0]-48)*1000+((U)p[2]-48)*100+((U)p[3]-48)*10+p[4]-48;
        i+=5;
    }else{
        while(i<d.n && d.p[i]!=sep){
            if(d.p[i]!='.')v=v*10+d.p[i]-48;
            i++;
        }
    }
    *cursor=i;*acc=v;
}
static void fixed_output(U value,U places){
    if(places>18)fail("invalid decimal places");
    if(!places){output(value);return;}
    U scale=1;
    for(U i=0;i<places;i++)scale*=10;
    printf("%" PRIu64 ".%0*" PRIu64 "\n",value/scale,(int)places,value%scale);
}

static unsigned char *bank_alloc(U size){
    /* Width is divisible by four and every group has 16 weights. */
#if defined(__linux__)
    return aligned_alloc(64,size);
#else
    return malloc(size);
#endif
}

#ifdef __AVX512BW__
/* Probe four adjacent record ends independently. This checks every byte
   before the fourth end. Each of four consecutive ranges must contain
   exactly one delimiter. No output or cursor is committed on failure. */
static inline bool record_four(const unsigned char *p,U sep,U end,U miss,U *stop,U *vals){
    __m512i lf=_mm512_set1_epi8((char)end);
    if(_mm256_cmpeq_epi8_mask(_mm256_loadu_si256((const __m256i*)p),_mm256_set1_epi8((char)end)))return false;
    U edges[5]={0},bad=0;
    #pragma GCC unroll 4
    for(int j=0;j<4;j++){
        U off=32+64*j;
        U bits=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+off),lf);
        if(!bits)return false;
        bad|=bits&(bits-1);
        edges[j+1]=off+1+__builtin_ctzll(bits);
    }
    if(bad)return false;
    #pragma GCC unroll 4
    for(int j=0;j<4;j++){
        const unsigned char *r=p+edges[j];
        unsigned mask=_mm256_cmpeq_epi8_mask(_mm256_loadu_si256((const __m256i*)r),_mm256_set1_epi8((char)sep));
        unsigned rest=mask&(mask-1);
        if(!rest)return false;
        unsigned start=1+__builtin_ctz(rest);
        if(start>26 || ((mask>>start)&63)!=32 || edges[j]+start+6>=edges[j+1])return false;
        const unsigned char *v=r+start;
        __m128i x=_mm_loadl_epi64((const __m128i *)v);
        if(v[0]==miss || (_mm_movemask_epi8(_mm_cmpeq_epi8(x,_mm_set1_epi8(46)))&31)!=2)return false;
        vals[j]=((U)v[0]*10+v[2])*100+((U)v[3]*10+v[4])-48*1111;
    }
    *stop=edges[4];return true;
}
/* Reject every noncanonical row without committing a cursor or reduction.
   Two field boundaries, a d.ddd value and its terminator must precede EOL. */
static inline bool record_value(D d,U pos,U sep,U end,U miss,U *stop,U *v){
    if(d.n-pos<80)return false;
    const unsigned char *p=d.p+pos;
    __m512i first=_mm512_loadu_si512(p),lf=_mm512_set1_epi8((char)end);
    U seps=_mm512_cmpeq_epi8_mask(first,_mm512_set1_epi8((char)sep));
    U rest=seps&(seps-1);
    if(!rest)return false;
    U start=1+__builtin_ctzll(rest);
    if(start>58 || ((seps>>start)&63)!=32)return false;
    U early=_mm512_cmpeq_epi8_mask(first,lf);
    U late=_mm512_cmpeq_epi8_mask(_mm512_loadu_si512(p+16),lf);
    if((early&65535)||!late)return false;
    U next=16+__builtin_ctzll(late);
    if(next<=start+5)return false;
    const unsigned char *s=p+start;
    /* Unsigned arithmetic is exact even for nondigits. Reject any extra
       decimal point because the source loop ignores every such byte. */
    /* One comparison validates all five decimal-point locations. */
    __m128i field=_mm_loadl_epi64((const __m128i *)s);
    if(s[0]==miss || (_mm_movemask_epi8(_mm_cmpeq_epi8(field,_mm_set1_epi8(46)))&31)!=2)return false;
    *v=((U)s[0]*10+s[2])*100+((U)s[3]*10+s[4])-48*1111;
    *stop=pos+next;return true;
}
#endif
