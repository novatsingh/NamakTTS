// One request at a time. The compiled frontend, model and prosody run offline.
#include <stdlib.h>
#include <stdio.h>
#include <math.h>
#include <stdint.h>
#include <string.h>
#include <setjmp.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <sys/mman.h>
#endif
static const char *requested_style;
#include "prosody.h"
typedef uint64_t U;
typedef _Float16 Half;
static jmp_buf recover;
static const char *reason;
static void fail(const char *s){reason=s;longjmp(recover,1);}
void speech_error(void){fail("Could not synthesize this text. Try a shorter sentence.");}
int nmk_bcmp(const void*a,const void*b,U n){return memcmp(a,b,n);}
U nmk_pthread_self(void){return 1;}
int nmk_madvise(U a,U n,int advice){return 0;}
int nmk_posix_memalign(void **p,U align,U n){
#ifdef _WIN32
    if(align>16)return 12;
    *p=malloc(n);return !*p;
#else
    return posix_memalign(p,align,n);
#endif
}
U nmk_mmap(U a,U n,int p,int flags,int fd,U off){
#ifdef _WIN32
    // The single-request desktop process owns its allocation until exit.
    void *ptr=VirtualAlloc(NULL,n,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
    return ptr?(U)ptr:~0ULL;
#else
    return (U)mmap(NULL,n,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
#endif
}
int nmk_munmap(U a,U n){
#ifdef _WIN32
    return 0;
#else
    return munmap((void*)a,n);
#endif
}
U voca_narrow(void){return 0;}
void voca_mul16(const Half*a,U step,U k,U taps,const Half*w,U stride,const Half*b,U n,Half*y,U ld,U turned,U blocks){
    for(int i=0;i<blocks*32;i++)for(int col=0;col<n;col+=32){
        float tmp[32]={0};int count=n-col<32?n-col:32;
        for(int j=0;j<count;j++)if(b)tmp[j]=b[col+j];
        for(int t=0;t<taps;t++)for(int h=0;h<k;h++){
            float x=a[h*step+i+t];
            for(int j=0;j<count;j++)tmp[j]+=x*(float)w[(t*k+h)*stride+col+j];
        }
        for(int j=0;j<count;j++)y[turned?(col+j)*ld+i:i*ld+col+j]=tmp[j];
    }
}
void voca_mul32(U m,U n,U k,const float*a,U lda,const float*w,const float*pack,const float*b,float*y,U ld,U relu){
    for(int r=0;r<m;r++){
        float *out=y+r*ld;
        memcpy(out,b,n*4);
        for(int h=0;h<k;h++)for(int j=0;j<n;j++)out[j]+=a[r*lda+h]*w[h*n+j];
        if(relu)for(int j=0;j<n;j++)out[j]=fmaxf(out[j],0);
    }
}
void cblas_sgemm(int order,int ta,int tb,int m,int n,int k,float alpha,const float*a,int lda,const float*b,int ldb,float beta,float*c,int ldc){
    for(int r=0;r<m;r++)for(int j=0;j<n;j++){
        float sum=0;
        for(int h=0;h<k;h++)sum+=a[r*lda+h]*b[tb==111?h*ldb+j:j*ldb+h];
        c[r*ldc+j]=alpha*sum+(beta?beta*c[r*ldc+j]:0);
    }
}
void namaktts_depth3(U rows,const float*a,const float*w,const float*b,float*out){
    for(int i=0;i<rows;i++)for(int j=0;j<128;j++){
        float sum=b[j];
        for(int t=0;t<7;t++)sum+=a[(i+t)*128+j]*w[t*128+j];
        out[i*128+j]=sum;
    }
}
// Portable version of the 0.8 acoustic normalization. Independent lanes
// allow Clang and GCC to vectorize for the CPU selected by the host build.
U namaktts_frames8(U rows,const float *x,const float *scale,const float *bias,float *y){
    for(U r=0;r<rows;r++,x+=128,y+=128){
        float sum[16],z[128];
        for(int i=0;i<16;i++)
            sum[i]=((x[i]+x[i+16])+(x[i+32]+x[i+48]))+
                   ((x[i+64]+x[i+80])+(x[i+96]+x[i+112]));
        for(int d=8;d;d/=2)for(int i=0;i<d;i++)sum[i]+=sum[i+d];
        float mean=sum[0]*(1.f/128);
        for(int i=0;i<128;i++)z[i]=x[i]-mean;
        for(int i=0;i<16;i++){
            float q[4];
            for(int j=0;j<4;j++){
                float a=z[i+32*j],b=z[i+32*j+16];
                q[j]=a*a+b*b;
            }
            sum[i]=(q[0]+q[1])+(q[2]+q[3]);
        }
        for(int d=8;d;d/=2)for(int i=0;i<d;i++)sum[i]+=sum[i+d];
        float inv=1.f/sqrtf(sum[0]*(1.f/128)+1.e-5f);
        for(int i=0;i<128;i++)y[i]=(z[i]*inv)*scale[i]+bias[i];
    }
    return 1;
}
// Request the model's standard DSP path in place of x86 fused kernels.
U namaktts_joint6(void){return 0;}
U namaktts_grid7(void*a,void*b,void*c,void*d,void*e){return 0;}
U namaktts_join3(void*a,void*b,void*c,void*d,void*e,void*f){return 0;}
U namaktts_root(U a,float b,void*c,void*d,void*e,void*f,void*g){return 0;}
U namaktts_noise3(void*a,float b,void*c,void*d,void*e,void*f,void*g,void*h,void*i){return 0;}
U namaktts_ring6(void*a,void*b,float c,void*d,void*e,void*f,void*g,void*h,void*i,void*j,void*k,void*l,void*m,void*n,void*o,void*p,void*q,void*r,float s,void*t){return 0;}
double namaktts_source3(double p,double g,double h,float*x){return -1.;}
typedef struct {int n,dir;float cs[256],sn[256];} FFT;
static FFT plans[4];
void *vDSP_DFT_zrop_CreateSetup(void*prev,U n,int dir){
    if(n!=256 && n!=512)speech_error();
    FFT *p=plans+2*(n==512)+(dir<0);p->n=n;p->dir=dir;
    for(int i=0;i<n/2;i++){
        double angle=-dir*6.283185307179586*i/n;
        p->cs[i]=cos(angle);p->sn[i]=sin(angle);
    }
    return p;
}
void vDSP_DFT_Execute(FFT*p,const float*a,const float*b,float*c,float*d){
    int n=p->n,m=n/2;
    float re[512],im[512];
    for(int i=0,j=0;i<n;i++){
        if(p->dir==1){re[j]=i%2?b[i/2]:a[i/2];im[j]=0;}
        else {re[j]=i==m?b[0]:a[i>m?n-i:i];im[j]=i==0||i==m?0:i>m?-b[n-i]:b[i];}
        int bit=m;while(bit && (j&bit)){j^=bit;bit>>=1;}j^=bit;
    }
    for(int h=1;h<n;h*=2)for(int s=0;s<n;s+=2*h)for(int j=0;j<h;j++){
        int t=j*m/h,x=s+j,y=x+h;
        float u=re[y]*p->cs[t]-im[y]*p->sn[t],v=re[y]*p->sn[t]+im[y]*p->cs[t];
        re[y]=re[x]-u;im[y]=im[x]-v;re[x]+=u;im[x]+=v;
    }
    for(int i=0;i<m;i++){
        if(p->dir==1){c[i]=2*re[i];d[i]=2*(i?im[i]:re[m]);}
        else {c[i]=re[2*i];d[i]=re[2*i+1];}
    }
}
static FILE *out;
static unsigned samples,used;
static char text[4097];
static const char *folder;
static void load(const char *file,void *buffer,U n){
    char path[4096];
    snprintf(path,sizeof path,"%s/%s",folder,file);
    FILE *f=fopen(path,"rb");
    if(!f)fail("Missing voice data");
    int ok=fread(buffer,1,n,f)==n && fgetc(f)==EOF;
    fclose(f);
    if(!ok)fail("Invalid voice data");
}
U namak_input(void *weights,void *front,void *input){
    load("weights.bin",weights,3781184);
    load("front.bin",front,5134366);
    memcpy(input,text,used);return used;
}
void namaktts_put(const float *pcm,U count){
    if(count>24000*300-samples)fail("Please split the text into shorter paragraphs");
    for(U i=0;i<count;i++){
        int v=(int)(fmaxf(-1,fminf(1,pcm[i]))*32767.f);
        fputc(v&255,out);fputc((v>>8)&255,out);
    }
    samples+=count;
}
extern unsigned char synthesize(void);
static const char *speech(const char *model,const char *src,const char *dest,const char *style){
    requested_style=style;sty=NULL;reason=NULL;folder=model;samples=0;
    FILE *in=fopen(src,"rb");
    if(!in)return "Cannot read the text file";
    used=fread(text,1,sizeof(text),in);fclose(in);
    if(!used||used>4096)return "Enter 1 to 4096 bytes of English text";
    out=fopen(dest,"wbx");
    if(!out)return "Choose a new output file";
    if(!setjmp(recover)){
        uint32_t header[]={0x46464952,0,0x45564157,0x20746d66,16,65537,24000,48000,1048578,0x61746164,0};
        fwrite(header,1,44,out);
        if(synthesize()||!samples)fail("No speech generated");
        header[1]=36+samples*2;header[10]=samples*2;
        if(fseek(out,0,SEEK_SET)||fwrite(header,1,44,out)!=44||fflush(out)||ferror(out))fail("Cannot save speech");
    }
    fclose(out);if(reason)remove(dest);
    return reason;
}
#include "app.h"
