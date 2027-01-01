/* Linux, loopback only. One length-prefixed request per connection.
   fd ownership stays with this event loop. Only the callback borrows the body. */
#ifndef __linux__
#error "serve requires the Linux backend"
#else
#include <poll.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <time.h>
#include <errno.h>
#define NAMAK_PEERS 128
#define NAMAK_MAX_BODY (1024*1024)
typedef struct {
    unsigned char header[8193],result[256],*payload;
    size_t received,bytes,sent,reply;
    U deadline;
    bool borrowed;
} Peer;
static U millis(void){
    struct timespec ts;
    if(clock_gettime(CLOCK_MONOTONIC,&ts))fail("clock failed");
    return (U)ts.tv_sec*1000+ts.tv_nsec/1000000;
}
static void discard(struct pollfd *p,Peer *x){
    close(p->fd);p->fd=-1;if(!x->borrowed)free(x->payload);
}
static bool retry_io(void){return errno==EINTR||errno==EAGAIN||errno==EWOULDBLOCK;}
#include <strings.h>
/* Strict one-request HTTP subset. Never reuse or forward the connection. */
static int parse_http(Peer *c){
    char *p=(char*)c->header,*end=strstr(p,"\r\n\r\n");
    /* A binary body may already be in the same read. Only the header is text.
       The read is NUL terminated and the 4096 byte header limit is independent. */
    if(!end)return c->received>=4096||memchr(c->header,0,c->received)?-1:0;
    if((size_t)(end+4-(char*)c->header)>4096)return -1;
    if(strncmp(p,"POST /count HTTP/1.1\r\n",22))return -1;
    bool host=false,length=false;
    p+=22;
    while(p<end){
        char *e=strstr(p,"\r\n");
        if(!e||e>end)return -1;
        *e=0;
        for(char *k=p;k<e;k++)if((unsigned char)*k<32||*k==127)return -1;
        char *v=strchr(p,':');
        if(!v||v==p)return -1;
        for(char *k=p;k<v;k++)if(*k==' ')return -1;
        *v++=0;while(*v==' ')v++;
        if(!strcasecmp(p,"Host")){
            if(host||!*v)return -1;
            host=true;
        }else if(!strcasecmp(p,"Content-Length")){
            if(length||!*v)return -1;
            length=true;
            for(;*v;v++){
                if(*v<'0'||*v>'9')return -1;
                c->bytes=c->bytes*10+(*v-'0');
                if(c->bytes>NAMAK_MAX_BODY)return -1;
            }
        }else if(!strcasecmp(p,"Transfer-Encoding")||!strcasecmp(p,"Expect"))return -1;
        p=e+2;
    }
    size_t n=c->received-(size_t)(end+4-(char*)c->header);
    if(!host||!length||n>c->bytes)return -1;
    if(n==c->bytes){
        c->payload=(unsigned char *)(end+4);
        c->borrowed=true;c->received=n;return 1;
    }
    c->payload=malloc(c->bytes?c->bytes:1);
    if(!c->payload)return -1;
    memcpy(c->payload,end+4,n);c->received=n;
    return 1;
}
/* The event loop owns sockets and payloads. Workers borrow an immutable body
   until they publish a completion. One outstanding job per connection. */
typedef struct {int slot;D input;} Request;
typedef struct {int slot;U value,elapsed;} Answer;
static U time_ns(void){
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t))fail("clock failed");
    return (U)t.tv_sec*1000000000+t.tv_nsec;
}
// Learn callback time separately for small, medium and large requests.
static int size_class(U bytes){return bytes<=8192?0:bytes<=65536?1:2;}
static void record_time(U *means,U bytes,U elapsed){
    int k=size_class(bytes);
    U sample=elapsed>1000000?1000000:elapsed;
    means[k]=(7*means[k]+sample)/8;
}
typedef struct {
    pthread_mutex_t mu;
    pthread_cond_t ready;
    Request jobs[NAMAK_PEERS];
    int head,count,pipefd[2];
    bool done;
    U (*handle)(D);
    pthread_t threads[3];
} Async;
static void *respond(void *arg){
    Async *a=arg;
    for(;;){
        pthread_mutex_lock(&a->mu);
        while(!a->count&&!a->done)pthread_cond_wait(&a->ready,&a->mu);
        if(a->done){pthread_mutex_unlock(&a->mu);return NULL;}
        Request r=a->jobs[a->head];
        a->head=(a->head+1)%NAMAK_PEERS;a->count--;
        pthread_mutex_unlock(&a->mu);
        U t=time_ns(),result=a->handle(r.input);
        Answer ans={r.slot,result,time_ns()-t};
        ssize_t sent;
        do{sent=write(a->pipefd[1],&ans,sizeof ans);}while(sent<0&&errno==EINTR);
        if(sent!=sizeof ans)fail("completion queue failure");
    }
}
static void enqueue(Async *a,int slot,D input){
    pthread_mutex_lock(&a->mu);
    if(a->count>=NAMAK_PEERS)fail("queue capacity");
    a->jobs[(a->head+a->count++)%NAMAK_PEERS]=(Request){slot,input};
    pthread_cond_signal(&a->ready);
    pthread_mutex_unlock(&a->mu);
}
static void format_reply(Peer *c,U v){
    char json[64];
    int n=snprintf(json,sizeof json,"{\"result\":%" PRIu64 "}\n",v);
    c->reply=snprintf((char*)c->result,sizeof c->result,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s",n,json);
}
static void event_loop(U (*handle)(D),U port,U limit,bool http,bool async){
    Async a={.mu=PTHREAD_MUTEX_INITIALIZER,.ready=PTHREAD_COND_INITIALIZER,.handle=handle};
    if(async){
        if(pipe2(a.pipefd,O_CLOEXEC|O_NONBLOCK))fail("pipe");
        for(int k=0;k<3;k++)if(pthread_create(a.threads+k,NULL,respond,&a))fail("worker failed");
    }
    if(port>65535 || !limit)fail("invalid port or request limit");
    int sock=socket(AF_INET,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0);
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_addr.s_addr=htonl(INADDR_LOOPBACK),.sin_port=htons((uint16_t)port)};
    socklen_t alen=sizeof addr;
    if(sock<0||bind(sock,(struct sockaddr*)&addr,alen)||listen(sock,128)||getsockname(sock,(struct sockaddr*)&addr,&alen))fail("listen failed");
    /* Keep the notification pipe directly before listener and active peers. */
    struct pollfd slots[NAMAK_PEERS+2], *f=slots+1;
    int high=0;
    Peer peers[NAMAK_PEERS+1];
    for(int i=1;i<=NAMAK_PEERS;i++)f[i]=(struct pollfd){.fd=-1};
    f[0]=(struct pollfd){.fd=sock,.events=POLLIN};
    printf("%u\n",(unsigned)ntohs(addr.sin_port));fflush(stdout);
    slots[0]=(struct pollfd){.fd=async?a.pipefd[0]:-1,.events=POLLIN};
    U completed=0,means[3]={1000,4000,60000};
    while(completed<limit){
        int slot=1;
        while(slot<=NAMAK_PEERS && f[slot].fd>=0)slot++;
        f[0].events=slot<=NAMAK_PEERS?POLLIN:0;
        while(high>0 && f[high].fd<0)high--;
        if(poll(slots,high+2,100)<0){if(errno==EINTR)continue;fail("poll failed");}
        U now=millis();
        if(async&&(slots[0].revents&POLLIN)){
            /* Each worker writes a single atomic record. Drain completions in bounded groups. */
            Answer ready[16];
            ssize_t got=read(a.pipefd[0],ready,sizeof ready);
            if(got<0&&!retry_io())fail("completion read failed");
            if(got>0 && (size_t)got%sizeof(Answer))fail("partial completion");
            for(int k=0;k<got/(ssize_t)sizeof(Answer);k++){
                Answer ans=ready[k];
                Peer *c=&peers[ans.slot];
                record_time(means,c->bytes,ans.elapsed);
                format_reply(c,ans.value);
                f[ans.slot].events=POLLOUT;f[ans.slot].revents|=POLLOUT;
            }
        }
        if(slot<=NAMAK_PEERS && (f[0].revents&POLLIN)){
            /* Bound accept bursts to avoid starving existing clients. */
            for(int burst=0;burst<8 && slot<=NAMAK_PEERS;burst++){
            int fd=accept4(sock,NULL,NULL,SOCK_NONBLOCK|SOCK_CLOEXEC);
            if(fd>=0){
                /* Nonblocking sockets can be read immediately. EAGAIN resumes via poll. */
                f[slot]=(struct pollfd){.fd=fd,.events=POLLIN,.revents=POLLIN};
                if(slot>high)high=slot;
                Peer *peer=&peers[slot];
                peer->payload=NULL;peer->received=peer->bytes=peer->sent=peer->reply=0;
                peer->borrowed=false;peer->deadline=now+5000;
                do{slot++;}while(slot<=NAMAK_PEERS && f[slot].fd>=0);
            }else if(!retry_io())fail("accept failed");
            else break;
            }
        }
        for(int i=1;i<=high && completed<limit;i++){
            struct pollfd *q=&f[i];Peer *c=&peers[i];
            if(q->fd<0||!q->events)continue;
            if(c->deadline<=now||(q->revents&(POLLERR|POLLNVAL))){discard(q,c);continue;}
            if(!(q->events&q->revents)){
                if(q->revents&POLLHUP)discard(q,c);
                continue;
            }
            if(q->events==POLLIN){
                bool head=!c->payload;
                unsigned char *at=head?c->header+c->received:c->payload+c->received;
                size_t size=(head?(http?8192:4):c->bytes)-c->received;
                ssize_t r=recv(q->fd,at,size,0);
                if(r<=0){if(!r||!retry_io())discard(q,c);continue;}
                c->received+=(size_t)r;
                if(head&&http){
                    c->header[c->received]=0;int ok=parse_http(c);
                    if(ok<0){
                        c->reply=snprintf((char*)c->result,sizeof c->result,"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
                        q->events=POLLOUT;continue;
                    }
                    if(!ok)continue;
                }else if(head){
                    if(c->received<4)continue;
                    for(int k=0;k<4;k++)c->bytes=c->bytes*256+c->header[k];
                    if(c->bytes>NAMAK_MAX_BODY){discard(q,c);continue;}
                    c->payload=malloc(c->bytes?c->bytes:1);
                    if(!c->payload){discard(q,c);continue;}
                    c->received=0;
                }
                /* One further nonblocking read after the header avoids an extra
                   poll for a body already present in the socket. */
                if(head && c->received<c->bytes){
                    ssize_t extra=recv(q->fd,c->payload+c->received,c->bytes-c->received,0);
                    if(extra<=0){if(!extra||!retry_io())discard(q,c);continue;}
                    c->received+=(size_t)extra;
                }
                if(c->received==c->bytes){
                    if(async && (c->bytes>262144 || means[size_class(c->bytes)]>24000)){
                        q->events=0;
                        enqueue(&a,i,(D){c->payload,c->bytes});
                        continue;
                    }
                    U before=async?time_ns():0;
                    U v=handle((D){c->payload,c->bytes});
                    if(async)record_time(means,c->bytes,time_ns()-before);
                    if(http)format_reply(c,v);
                    else{
                        for(int j=7;j>=0;j--){c->result[j]=v&255;v>>=8;}
                        c->reply=8;
                    }
                    q->events=POLLOUT;
                }
            }
            /* Try a ready response now, retaining sent for partial writes. */
            if(q->events==POLLOUT){
                ssize_t r=send(q->fd,c->result+c->sent,c->reply-c->sent,MSG_NOSIGNAL);
                if(r<=0){if(!r||!retry_io())discard(q,c);continue;}
                c->sent+=(size_t)r;
                if(c->sent==c->reply){completed++;discard(q,c);}
            }
        }
    }
    if(async){
        pthread_mutex_lock(&a.mu);a.done=true;pthread_cond_broadcast(&a.ready);pthread_mutex_unlock(&a.mu);
        for(int k=0;k<3;k++)pthread_join(a.threads[k],NULL);
        close(a.pipefd[0]);close(a.pipefd[1]);pthread_mutex_destroy(&a.mu);pthread_cond_destroy(&a.ready);
    }
    for(int i=1;i<=NAMAK_PEERS;i++)if(f[i].fd>=0)discard(&f[i],&peers[i]);
    close(sock);
}
static void namak_listen(U (*h)(D),U p,U n){event_loop(h,p,n,false,false);}
static void namak_http(U (*h)(D),U p,U n){event_loop(h,p,n,true,false);}
static void namak_async(U (*h)(D),U p,U n){event_loop(h,p,n,true,true);}
#endif
