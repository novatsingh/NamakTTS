
/* The table exposes integer handles only. Every lookup validates liveness.
   Handles increase monotonically, including across a rewind. */
typedef struct {U id,l,r;} NamakPair;
static NamakPair **namak_slots;
static size_t namak_used, namak_capacity;
static U namak_epoch;
static U namak17_mark(void){return namak_used;}
static U namak17_pair(U l,U r){
    if(namak_used>=16777216 || namak_epoch>=((U)1<<40)-1)fail("pair limit exceeded");
    if(namak_used==namak_capacity){
        size_t cap=namak_capacity?2*namak_capacity:64;
        NamakPair **p=realloc(namak_slots,cap*sizeof *p);
        if(!p)fail("pair table allocation failed");
        namak_slots=p;namak_capacity=cap;
    }
    NamakPair *v=malloc(sizeof *v);
    if(!v)fail("pair allocation failed");
    U id=((++namak_epoch)<<24)|namak_used;
    *v=(NamakPair){id,l,r};namak_slots[namak_used++]=v;
    return id;
}
static NamakPair *namak_live(U id){
    U i=id&0xffffff;
    if(i>=namak_used||namak_slots[i]->id!=id)fail("invalid or expired pair");
    return namak_slots[i];
}
static U namak17_first(U id){return namak_live(id)->l;}
static U namak17_second(U id){return namak_live(id)->r;}
static void namak_rewind(U m){
    if(m>namak_used)fail("invalid pair mark");
    while(namak_used>m)free(namak_slots[--namak_used]);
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
