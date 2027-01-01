/* Narrow native storage adapter. SQLite public C ABI, zlib single-member gzip. */
#define NAMAK_SQLITE 1
#include <zlib.h>
typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
extern int sqlite3_open(const char*,sqlite3**);
extern int sqlite3_close(sqlite3*);
extern int sqlite3_exec(sqlite3*,const char*,int(*)(void*,int,char**,char**),void*,char**);
extern int sqlite3_prepare_v2(sqlite3*,const char*,int,sqlite3_stmt**,const char**);
extern int sqlite3_bind_int64(sqlite3_stmt*,int,long long);
extern int sqlite3_reset(sqlite3_stmt*);
extern int sqlite3_step(sqlite3_stmt*);
extern int sqlite3_finalize(sqlite3_stmt*);
extern const unsigned char *sqlite3_column_text(sqlite3_stmt*,int);
static void namak_archive(D packet,U output){
    const unsigned cap=64u<<20;
    if(!packet.n || packet.n>cap)fail("compressed size out of range");
    unsigned char *buf=malloc(cap);
    z_stream z={0};
    if(!buf||inflateInit2(&z,31)!=Z_OK)fail("cannot initialize gzip");
    z.next_in=(Bytef*)packet.p;z.avail_in=(unsigned)packet.n;
    z.next_out=buf;z.avail_out=cap;
    int state=inflate(&z,Z_FINISH);
    size_t size=z.total_out,extra=z.avail_in;
    inflateEnd(&z);
    if(state!=Z_STREAM_END||extra||!size)fail("invalid or oversized gzip member");
    const char *target=arg(output);
    int f=open(target,O_CREAT|O_EXCL|O_WRONLY,0600);
    if(f<0)fail("choose a new database path");
    close(f);
    sqlite3 *db=NULL;
    sqlite3_stmt *st=NULL;
    if(sqlite3_open(target,&db)||
       sqlite3_exec(db,"BEGIN IMMEDIATE;CREATE TABLE ledger(bucket INTEGER,units INTEGER,price INTEGER)",NULL,NULL,NULL)||
       sqlite3_prepare_v2(db,"INSERT INTO ledger SELECT * FROM (VALUES "
           "(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),"
           "(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?),(?,?,?)"
           ") LIMIT ?",-1,&st,NULL))goto bad;
    /* 16 rows, 48 data parameters. LIMIT excludes stale tail bindings. */
    int pending=0;
    size_t pos=0;
    /* Bounded aggregation during import, with SQLite fallback for wider keys. */
    U total=0,counts[256]={0},amounts[256]={0};
    bool compact=true;
    while(pos<size){
        U fields[3]={0};
        for(int i=0;i<3;i++){
            if(pos>=size||buf[pos]<'0'||buf[pos]>'9')goto bad;
            while(pos<size&&buf[pos]>='0'&&buf[pos]<='9'){
                fields[i]=fields[i]*10+buf[pos++]-'0';
                if(fields[i]>UINT32_MAX)goto bad;
            }
            if(pos>=size||buf[pos++]!=(i==2?'\n':','))goto bad;
            if(sqlite3_bind_int64(st,3*pending+i+1,(long long)fields[i]))goto bad;
        }
        U value=fields[1]*fields[2];
        if(value>INT64_MAX-total)goto bad;
        total+=value;
        if(fields[0]<256){counts[fields[0]]++;amounts[fields[0]]+=value;}
        else compact=false;
        if(++pending==16 || pos==size){
            if(sqlite3_bind_int64(st,49,pending)||sqlite3_step(st)!=101||sqlite3_reset(st))goto bad;
            pending=0;
        }
    }
    sqlite3_finalize(st);st=NULL;
    if(sqlite3_exec(db,"CREATE INDEX buckets ON ledger(bucket);"
        "CREATE TABLE changed_keys(bucket INTEGER PRIMARY KEY);"
        "CREATE TABLE totals(bucket INTEGER PRIMARY KEY,n INTEGER,amount INTEGER);"
        "CREATE TRIGGER inserted AFTER INSERT ON ledger BEGIN INSERT OR IGNORE INTO changed_keys VALUES(new.bucket);DELETE FROM totals WHERE bucket=new.bucket;END;"
        "CREATE TRIGGER removed AFTER DELETE ON ledger BEGIN INSERT OR IGNORE INTO changed_keys VALUES(old.bucket);DELETE FROM totals WHERE bucket=old.bucket;END;"
        "CREATE TRIGGER changed AFTER UPDATE ON ledger BEGIN INSERT OR IGNORE INTO changed_keys VALUES(old.bucket);INSERT OR IGNORE INTO changed_keys VALUES(new.bucket);DELETE FROM totals WHERE bucket IN(old.bucket,new.bucket);END;",NULL,NULL,NULL))goto bad;
    if(compact){
        if(sqlite3_prepare_v2(db,"INSERT INTO totals VALUES(?,?,?)",-1,&st,NULL))goto bad;
        for(int k=0;k<256;k++)if(counts[k]){
            if(sqlite3_bind_int64(st,1,k)||sqlite3_bind_int64(st,2,(long long)counts[k])||
               sqlite3_bind_int64(st,3,(long long)amounts[k])||
               sqlite3_step(st)!=101||sqlite3_reset(st))goto bad;
        }
        sqlite3_finalize(st);st=NULL;
    }else if(sqlite3_exec(db,"INSERT INTO totals SELECT bucket,count(*),sum(units*price) FROM ledger GROUP BY bucket;",NULL,NULL,NULL))goto bad;
    if(sqlite3_prepare_v2(db,"SELECT json_group_array(json_object('key',bucket,'rows',n,'amount',amount)) FROM (SELECT * FROM totals ORDER BY bucket)",-1,&st,NULL)||
       sqlite3_step(st)!=100)goto bad;
    const unsigned char *json=sqlite3_column_text(st,0);
    if(!json||sqlite3_exec(db,"COMMIT",NULL,NULL,NULL))goto bad;
    puts((const char*)json);
    sqlite3_finalize(st);sqlite3_close(db);free(buf);return;
bad:
    sqlite3_finalize(st);
    if(db)sqlite3_close(db);
    unlink(target);free(buf);
    fail("invalid numeric CSV, total overflow or SQLite failure");
}
extern int sqlite3_open_v2(const char*,sqlite3**,int,const char*);
static void namak_lookup(U input_index,U key){
    sqlite3 *db=NULL;sqlite3_stmt *st=NULL;
    if(key>UINT32_MAX||sqlite3_open_v2(arg(input_index),&db,1,NULL))fail("ledger open failed");
    const char *fast="SELECT json_object('key',?1,'rows',n,'amount',amount) FROM totals WHERE bucket=?1";
    const char *scan="SELECT json_object('key',?1,'rows',count(*),'amount',coalesce(sum(units*price),0)) FROM ledger WHERE bucket=?1";
    if(sqlite3_prepare_v2(db,fast,-1,&st,NULL)||sqlite3_bind_int64(st,1,(long long)key)||sqlite3_step(st)!=100){
        sqlite3_finalize(st);st=NULL;
        if(sqlite3_prepare_v2(db,scan,-1,&st,NULL)||sqlite3_bind_int64(st,1,(long long)key)||sqlite3_step(st)!=100)
            fail("ledger lookup failed");
    }
    const unsigned char *text=sqlite3_column_text(st,0);
    if(!text)fail("lookup output unavailable");
    puts((const char*)text);sqlite3_finalize(st);sqlite3_close(db);
}
/* Pick a summary only if this range is clean in the same SQLite snapshot.
   Old schemas and invalidated ranges use the original grouped scan. */
static void namak_range(U input_index,U lo,U hi){
    sqlite3 *db=NULL;sqlite3_stmt *st=NULL;
    if(lo>hi||hi>UINT32_MAX||sqlite3_open_v2(arg(input_index),&db,1,NULL)||
       sqlite3_exec(db,"BEGIN",NULL,NULL,NULL))fail("invalid range or database");
    const char *q="SELECT 1 FROM changed_keys WHERE bucket BETWEEN ?1 AND ?2 LIMIT 1";
    bool schema=sqlite3_prepare_v2(db,q,-1,&st,NULL)==0 &&
       sqlite3_bind_int64(st,1,(long long)lo)==0&&sqlite3_bind_int64(st,2,(long long)hi)==0;
    int status=schema?sqlite3_step(st):0;
    bool clean=status==101,dirty=status==100;
    sqlite3_finalize(st);st=NULL;
#ifdef NAMAK_FORCE_SCAN
    clean=false;dirty=false;
#endif
    const char *cached="SELECT json_group_array(json_object('key',bucket,'rows',n,'amount',amount)) FROM (SELECT * FROM totals WHERE bucket BETWEEN ?1 AND ?2 ORDER BY bucket)";
    const char *fallback="SELECT json_group_array(json_object('key',bucket,'rows',n,'amount',amount)) FROM (SELECT bucket,count(*) n,sum(units*price) amount FROM ledger WHERE bucket BETWEEN ?1 AND ?2 GROUP BY bucket ORDER BY bucket)";
    /* Triggers remove invalid totals and mark both sides of a key move.
       Keep the read transaction open for the whole decision and both sources. */
    const char *mixed="SELECT json_group_array(json_object('key',bucket,'rows',n,'amount',amount)) FROM ("
        "SELECT bucket,n,amount FROM totals WHERE bucket BETWEEN ?1 AND ?2 "
        "UNION ALL SELECT c.bucket,count(*),sum(l.units*l.price) FROM changed_keys AS c "
        "CROSS JOIN ledger AS l INDEXED BY buckets ON l.bucket=c.bucket "
        "WHERE c.bucket BETWEEN ?1 AND ?2 GROUP BY c.bucket ORDER BY 1)";
    if(sqlite3_prepare_v2(db,clean?cached:dirty?mixed:fallback,-1,&st,NULL)){
        sqlite3_finalize(st);st=NULL;
        if(sqlite3_prepare_v2(db,fallback,-1,&st,NULL))fail("no usable query plan");
    }
    if(sqlite3_bind_int64(st,1,(long long)lo)||
       sqlite3_bind_int64(st,2,(long long)hi)||sqlite3_step(st)!=100)fail("range query failed");
    const unsigned char *text=sqlite3_column_text(st,0);
    if(!text)fail("range serialization failed");
    puts((const char*)text);
    sqlite3_finalize(st);sqlite3_close(db);
}
