/* Contiguous buffers, with capacity reused at each allocation site. */
typedef struct {double *p; U n;} FArray;
typedef struct {uint8_t *p; U n;} ByteBuf;
static FArray new_farray(FArray *s,U n,double x){
    if(n>33554432 || n>SIZE_MAX/sizeof(double)) fail("float array too large");
    if(n>s->n || (s->n>131072 && n<s->n/8)){
        double *p=realloc(s->p,(n?n:1)*sizeof *p);
        if(!p)fail("float allocation failed");
        *s=(FArray){p,n};
    }
    for(U i=0;i<n;i++)s->p[i]=x;
    return (FArray){s->p,n};
}
static ByteBuf new_bytebuf(ByteBuf *s,U n,U x){
    if(n>268435456 || x>255)fail("invalid byte buffer");
    if(n>s->n || (s->n>1048576 && n<s->n/8)){
        uint8_t *p=realloc(s->p,n?n:1);
        if(!p)fail("buffer allocation failed");
        *s=(ByteBuf){p,n};
    }
    if(n)memset(s->p,x,n);
    return (ByteBuf){s->p,n};
}
static inline double fa_read(FArray a,U i){if(i>=a.n)fail("index out of range");return a.p[i];}
static inline void fa_save(FArray a,U i,double x){if(i>=a.n)fail("index out of range");a.p[i]=x;}
static inline U bb_read(ByteBuf a,U i){if(i>=a.n)fail("index out of range");return a.p[i];}
static inline void bb_save(ByteBuf a,U i,U x){if(i>=a.n||x>255)fail("byte or index out of range");a.p[i]=x;}
static void bb_write(ByteBuf a){if(a.n && fwrite(a.p,1,a.n,stdout)!=a.n)fail("byte write failed");}
static inline U namak17_load16le(D d,U i){
    if(i>=d.n||d.n-i<2)fail("invalid byte span");
    return (U)d.p[i]|((U)d.p[i+1]<<8);
}
static inline U namak17_load24le(D d,U i){
    if(i>=d.n||d.n-i<3)fail("invalid byte span");
    return (U)d.p[i]|((U)d.p[i+1]<<8)|((U)d.p[i+2]<<16);
}
