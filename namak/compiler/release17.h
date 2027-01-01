
/* The table exposes integer handles only. Every lookup validates liveness.
   Handles increase monotonically, including across a rewind. */
typedef struct {U id,l,r;} NamakPair;
/* Each node has one checked handle. Retain pages up to the high-water mark. */
static NamakPair *namak_pages[16384];
static size_t namak_used,namak_committed,namak_recent_peak,namak_windows;
static U namak_epoch;
static U namak17_mark(void){return namak_used;}
static U namak17_pair(U l,U r){
    if(namak_used>=16777216 || namak_epoch>=((U)1<<40)-1)fail("pair limit exceeded");
    U i=namak_used++,page=i>>10;
    if(!namak_pages[page]){
        namak_pages[page]=malloc(1024*sizeof(NamakPair));
        if(!namak_pages[page])fail("pair allocation failed");
        namak_committed=page+1;
    }
    U id=((++namak_epoch)<<24)|i;
    namak_pages[page][i&1023]=(NamakPair){id,l,r};
    return id;
}
static inline NamakPair *namak_live(U id){
    U i=id&0xffffff;
    if(i>=namak_used)fail("invalid or expired pair");
    NamakPair *p=&namak_pages[i>>10][i&1023];
    if(p->id!=id)fail("invalid or expired pair");
    return p;
}
static U namak17_first(U id){return namak_live(id)->l;}
static U namak17_second(U id){return namak_live(id)->r;}
static void namak_rewind(U m){
    if(m>namak_used)fail("invalid pair mark");
    if(namak_used>namak_recent_peak)namak_recent_peak=namak_used;
    if(++namak_windows==64){
        size_t keep=(namak_recent_peak+1023)/1024+4;
        if(namak_committed>keep*2)while(namak_committed>keep){free(namak_pages[--namak_committed]);namak_pages[namak_committed]=NULL;}
        namak_recent_peak=0;namak_windows=0;
    }
    namak_used=m;
}
static double namak17_sqrt64(double v){if(!(v>=0))fail("sqrt domain");return sqrt(v);}
static double namak17_real64(U bits){
    double v;memcpy(&v,&bits,8);if(!isfinite(v))fail("nonfinite real");return v;
}
static U namak17_bits64(double v){
    U u;if(!isfinite(v))fail("nonfinite real");memcpy(&u,&v,8);return u;
}
static D namak17_textview(D text){return text;}
static D namak17_span(D data,U start,U size){
    if(start>data.n || size>data.n-start)fail("invalid byte span");
    return sub(data,start,start+size);
}
static void namak_bytes(Array arr){
    unsigned char buf[4096];
    for(U i=0;i<arr.n;){
        size_t n=least(arr.n-i,sizeof buf);
        for(size_t j=0;j<n;j++){
            if(arr.p[i+j]>255)fail("byte outside 0..255");
            buf[j]=(unsigned char)arr.p[i+j];
        }
        if(fwrite(buf,1,n,stdout)!=n)fail("write failed");i+=n;
    }
}
static void namak_format(double v,U p){
    if(p>18)fail("invalid precision");
    printf("%.*f\n",(int)p,v);
}
static bool namak17_equal(D a,U i,D b,U j,U n){
    if(!n)return true;
    if(i<=a.n && j<=b.n && n<=a.n-i && n<=b.n-j)
        return memcmp(a.p+i,b.p+j,(size_t)n)==0;
    for(U k=0;k<n;k++){
        unsigned x=at(a,i+k);
        if(x!=at(b,j+k))return false;
    }
    return true;
}
