// NamakTTS bulk PCM transport. Two private files alternate for bulk workers.
// The request pipe synchronizes reuse. The parent finishes reading each
// slot before submitting another request for it. No speech survives process exit.
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <errno.h>
#define RESERVE (8u<<20)
static int audiofd=-1,altfd=-1,slot;
static int16_t *altmap;
static int16_t *samples;
static size_t count;
uint64_t namaktts_setup(void){
    const char* v=getenv("NAMAKTTS_BULK_FD");
    if(!v)return 0;
    audiofd=atoi(v);
    struct stat st;
    if(audiofd<3 || fstat(audiofd,&st) || !S_ISREG(st.st_mode) || st.st_size!=RESERVE)abort();
    samples=mmap(NULL,RESERVE,PROT_READ|PROT_WRITE,MAP_SHARED,audiofd,0);
    if(samples==MAP_FAILED)abort();
    const char *extra=getenv("NAMAKTTS_SECOND_FD");
    if(extra){
        altfd=atoi(extra);
        if(altfd<3 || altfd==audiofd || fstat(altfd,&st) || !S_ISREG(st.st_mode) || st.st_size!=RESERVE)abort();
        altmap=mmap(NULL,RESERVE,PROT_READ|PROT_WRITE,MAP_SHARED,altfd,0);
        if(altmap==MAP_FAILED)abort();
    }
    return 1;
}
AVX2 static void convert16(const float* x,int16_t* y,size_t n){
    size_t i=0;
    const __m256 lo=_mm256_set1_ps(-1.f),hi=_mm256_set1_ps(1.f),vol=_mm256_set1_ps(32767.f);
    for(;i+16<=n;i+=16){
        __m256 a=_mm256_min_ps(hi,_mm256_max_ps(lo,_mm256_loadu_ps(x+i)));
        __m256 b=_mm256_min_ps(hi,_mm256_max_ps(lo,_mm256_loadu_ps(x+i+8)));
        __m256i z=_mm256_packs_epi32(_mm256_cvttps_epi32(_mm256_mul_ps(a,vol)),_mm256_cvttps_epi32(_mm256_mul_ps(b,vol)));
        _mm256_storeu_si256((__m256i*)(y+i),_mm256_permute4x64_epi64(z,0xd8));
    }
    for(;i<n;i++)y[i]=(int16_t)(32767.f*fmaxf(-1.f,fminf(x[i],1.f)));
}
void namaktts_put(const float* x,uint64_t n){
    if(count+n>0x20000000u)abort();
    if((count+n)*2<=RESERVE)convert16(x,samples+count,n);
    else{
        int16_t temp[8192];
        while(n){
            size_t q=n>8192?8192:n;
            convert16(x,temp,q);
            size_t off=0;
            while(off<2*q){
                ssize_t k=pwrite(audiofd,(const char*)temp+off,2*q-off,count*2+off);
                if(k<0 && errno==EINTR)continue;
                if(k<=0)abort();
                off+=k;
            }
            count+=q;x+=q;n-=q;
        }
        return;
    }
    count+=n;
}
void namaktts_end(void){
    uint32_t size=(uint32_t)(count*2)|((uint32_t)slot<<31);
    if(altfd>=0){
        int f=audiofd;audiofd=altfd;altfd=f;
        int16_t *ptr=samples;samples=altmap;altmap=ptr;
        slot^=1;
    }
    ssize_t r;
    do{r=write(1,&size,4);}while(r<0 && errno==EINTR);
    if(r!=4)abort();
    count=0;
}
