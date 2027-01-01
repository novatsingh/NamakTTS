// Namak 0.31.0 voice target, NamakTTS 0.8. Single-threaded, one model per process.
// All state is reset for every request. No waveform, prior text or pitch cache.
#include <string.h>
typedef struct { float level,range,stress,fall,gain; int pace; } NamakStyle;
static const NamakStyle styles[]={
 {0,1,1,1,1,0},{-.024f,.72f,.74f,.85f,.65f,1},
 {.047f,1.22f,1.13f,.67f,1.14f,-1},{-.049f,.77f,.89f,1.3f,.82f,0},
 {.071f,1.45f,1.32f,.58f,1.25f,-1},
 {-.10f,.6f,.65f,1.35f,.8f,2}, {.03f,1.26f,1.3f,1.45f,1.18f,-1},
 {.094f,1.22f,1.01f,.52f,.84f,-1},{-.028f,.95f,.87f,1.18f,.95f,1}};
static const NamakStyle *sty;
static int style6,manual6;
static Take own6;
static const Take *take6;
static float effect6,amount6;
static float interp6(const float *t,float u){
    float f=fminf(63.9999f,fmaxf(0.f,u*64.f));
    int k=(int)f;return t[k]+(f-k)*(t[k+1]-t[k]);
}
static int kind6;
static const int named6[]={0,0,1,0,1,2,3,4,5};
static const int automatic6[]={0,1,2,1,3,4};
static const float tilt6[]={.00f,-.06f,.09f,-.175f,-.06f,.058f};
static const float volume6[]={0,.036f,-.19f,.205f,-.09f,-.030f};
static const float texture6[]={0,.02f,.085f,-.08f,.175f,.05f};
static void init6(void){
    const char *file=getenv("NAMAKTTS_TAKE"),*strength=getenv("NAMAKTTS_STRENGTH");
    amount6=strength?strtof(strength,NULL):1.f;
    if(!isfinite(amount6)||amount6<0||amount6>1.5f)exit(2);
    if(!file)return;
    FILE *f=fopen(file,"rb");
    if(!f||fread(&own6,sizeof own6,1,f)!=1||fgetc(f)!=EOF)exit(2);
    fclose(f);
    for(int i=0;i<65;i++){
       if(!(fabsf(own6.pitch[i])<=6&&fabsf(own6.energy[i])<=7&&fabsf(own6.sustain[i])<=.7f))exit(2);
    }
    manual6=1;
}
static float carry;
static int audit,has_next,group_age,sentence_id,air;
static unsigned shape_seed;
static int intent,previous;
typedef struct {float onset,terminal,drive,energy;} Delivery;
static const Delivery delivery[]={
 {0,0,1,0}, {.047f,-.042f,1.04f,-.006f}, {-.053f,-.03f,.78f,-.095f},
 {.065f,.008f,1.17f,.060f}, {.061f,-.075f,1.11f,.055f},
 {-.061f,.014f,.86f,-.048f}
};
static inline float ramp(float x){return env5[(int)(1024.f*fminf(1.f,fmaxf(0.f,x))+.5f)];}
void namak_context(uint64_t index,uint64_t count,uint64_t hint){
 if(!index){intent=0;carry=0;group_age=0;shape_seed=54321u;}
 previous=intent; intent=hint<=4?(int)hint:0;
 if(previous==4&&!intent)intent=5;
 has_next=(index+1<count); sentence_id=(int)index;
 if(!sty){
    const char *names[]={"natural","calm","happy","serious","excited","sad","angry","afraid","disgusted"};
    const char *s=getenv("NAMAKTTS_STYLE");
    sty=styles;
    if(s)for(int i=0;i<9;i++)if(!strcmp(s,names[i]))sty=styles+i;
    style6=sty-styles;init6();
    audit=getenv("NAMAKTTS_AUDIT")!=NULL;
    air=getenv("NAMAKTTS_DRY")==NULL;
 }
 if(sty!=styles || getenv("NAMAKTTS_LITERAL") || manual6)intent=0;
 kind6=style6?named6[style6]:automatic6[intent];
 take6=manual6?&own6:actor+kind6;
 effect6=amount6*(manual6?.92f:style6>=5?.85f:style6==2||style6==4?.73f:style6?.42f:intent?.53f:.19f);
}
static inline int boundary(int p){return (p>=5&&p<=10)||p==15||p==16||p==2;}
static inline float smooth(float x){x=fminf(1,fmaxf(0,x));return x*x*(3.f-2.f*x);}
// Move 10.67 ms at a time, preserving the sum within each phrase.
// Avoid stops and fricatives. Never remove the final frames of a vowel.
void namak_rhythm(uint64_t n,const uint32_t *id,const uint32_t *stress,uint32_t *d){
 // For neutral reading let the duration predictor place every vowel.
 if(!style6&&!manual6)return;
 int frames=0,first_lift=1;
 // Redistribute time between adjacent vowels. The live encoder can commit
 // after phones 10, 22, 34 etc. Never move frames across a commit boundary.
 int donor6=-1,start6=0;
 for(int r=0;r<(int)n;r++){
    if((r%12)==10 || boundary(id[r]))donor6=-1;
    if(boundary(id[r]))start6=r+1;
    if(id[r]<43 || d[r]<4)continue;
    if(stress[r]==1 && donor6>=0 && r-donor6<=10 && d[donor6]>=6 && d[r]<21){
       // Use only available lookahead for timing. The arc spans a typical breath group.
       float pos=fminf(1.f,(r-start6)*.028f);
       float hold=interp6(take6->sustain,pos);
       float demand=effect6*(1.f+2.5f*hold+(style6==5?.45f:0.f));
       if(demand>.46f){
          int hop=(demand>1.45f && d[donor6]>=8)?2:1;
          d[donor6]-=hop;d[r]+=hop;donor6=-1;
       }
    }else if(stress[r]!=1)donor6=r;
 }
 int weak=-1,focus=-1,spare=-1,accents=0,pauses=0,prior=-1,words=0;
 for(int i=0;i<(int)n;i++){
    // The live encoder commits ten phones, then twelve per step. Never debit
    // a committed vowel for an accent or pause outside that lookahead.
    if(frames<120 && i%12==10)weak=focus=spare=-1;
    frames+=d[i];
    int p=id[i];
    if(p==3)words++;
    if(p>=43){
        if(stress[i]==1){
            // Start the first stressed syllable a little sooner. Its duration
            // and the duration of the onset before it share the old budget.
            if(first_lift && i<10 && id[0]==1 && d[0]>=17 && d[i]<23){
                int shift=(d[i]<11?1:2)+(sentence_id!=0 && d[i]<15);
                d[0]-=shift;d[i]+=shift;
            }
            first_lift=0;
            if(weak>=0 && d[weak]>=5 && d[i]>=4 && d[i]<=17 && i-weak<=10 && (prior<0||i-prior>6)){
                d[weak]--;d[i]++;accents++;prior=i;
                weak=-1;
            }
            focus=i;
        }else if(d[i]>=5)weak=i;
        if(d[i]>=8 && stress[i]!=1)spare=i;
    }
    if(boundary(p)){
        int gap=(d[i]==0 && i+1<(int)n && id[i+1]==2)?i+1:i;
        if(d[gap]>0 && focus>=0 && !(gap!=i && gap%12==10 && frames<120)){
            int target=(p==5?(words<2?10:(words>5?23:16)):(p==9||p==10||p==15?24:(p==16?34:p==7?20:words>8?27:22)))+3*sty->pace;
            int donor=(spare>=0&&d[spare]>6)?spare:focus;
            if(d[gap]+1<target && d[donor]>=8 && (p!=2||words>3)){
                int shift=(p==5||p==15||p==9||p==10)&&d[donor]>=10?2:1;
                d[donor]-=shift;d[gap]+=shift;pauses++;
            }else if(d[gap]>target+1 && d[focus]<30){
                int give=(d[gap]>target+3 && d[focus]<22)?2:1;
                d[gap]-=give;d[focus]+=give;pauses++;
            }
        }
        focus=weak=spare=-1;words=0;
    }
 }
 
 if(audit)fprintf(stderr,"rhythm: accents=%d pauses=%d\n",accents,pauses);
}
// Detect common English wh- openings by phones, including how, who, where, why.
static int wh_word(const uint32_t *p,int n){
 int j=0;while(j<n && p[j]<17)j++;
 if(j+1>=n)return 0;
 int a=p[j],v=p[j+1];
 if(a==31)return v==57||v==63;
 if(a!=38)return 0;
 if(v==52||v==53||v==54||v==55)return j+2<n && p[j+2]==19;
 return v==47||v==50||v==51||v==60||v==70;
}
// Inhales use the existing noise excitation with a gently moving, band-limited
// spectral envelope. Restrict them to the interior of pauses after long phrases.
static int inhale(int begin,int stop,int final,float *noise){
    int available=stop-begin;
    if((!style6&&!manual6) || !air || group_age<255 || available<15 || (final && !has_next))return 0;
    int a=begin+3, b=stop-2, peak=a+(b-a)*3/5;
    if(a<12||peak<=a||b<=peak)return 0;
    float depth=(sty==styles+3?-.30f:sty==styles+4?.16f:0);
    for(int t=a;t<b;t++){
        float *q=noise+t*36;
        float u=(float)(t-a)/(b-a);
        float env=ramp((float)(t-a)/(peak-a))*ramp((float)(b-t)/(b-peak));
        // Leave any predicted consonant or lingering vowel tail alone.
        if(2*q[0]+q[32]>-9.5f)continue;
        float mix=ramp(env*2);
        for(int k=0;k<32;k++)q[k]*=1-mix;
        q[0]+=mix*(-2.47f);
        q[1]+=mix*(1.86f-.27f*u);
        q[2]+=mix*(-.87f);
        q[3]-=mix*.58f;
        q[4]-=mix*.49f;
        q[6]+=mix*.39f;
        for(int k=32;k<36;k++)q[k]+=mix*(-1.24f+depth-3.9f*(1-env)-q[k]);
    }
    return 1;
}
// Build one prominence envelope per syllable from stress, duration, and phrase
// position. The nucleus is the last primary stress, not the punctuation.
void namak_curve(uint64_t n,uint64_t count,const uint32_t*id,const uint32_t*stress,
 const uint32_t*d,float *restrict pitch,float *restrict harm,float *restrict noise){
 if(!n||n>6000||count>500)return;
 float accent[6000];memset(accent,0,n*sizeof(float));
 int at=0,first=0,end=0,token=0,peak=-1,prev=-60,words=0,syllables=0;
 int breaths=0,focus=0;
 float inherited=carry;
 const Delivery mood=delivery[intent];
 for(int i=0;i<(int)count;i++){
    int p=id[i],k=d[i];
    if(at+k>(int)n)return;
    if(p==1){first=end=at+k;}
    if(p==3)words++;
    if(p>=17)end=at+k;
    if(p>=43&&k>=2){
        syllables++;
        int c=at+k/2;
        if(stress[i]==1){
            peak=c;
            float prominence=(k>=10?1.f:.78f)*(c-prev<22?.54f:1.f);
            if(!words && prev<0)prominence*=.88f;
            int up=k/2+5,down=k/2+9;
            for(int t=c-up;t<=c+down;t++){
                if(t<first||t>=(int)n)continue;
                float q=prominence*ramp(1.f-fabsf(t-c)/(t<c?up:down));
                accent[t]=fmaxf(accent[t],q);
            }
            prev=c;
        }
    }
    if(boundary(p)||i+1==(int)count){
        if(end>first+5){
           int yesno=p==7&&!wh_word(id+token,i-token);
           int continuing=(p==5||p==9||p==10||p==15);
           float close=yesno?.123f:(continuing?(syllables>5?.048f:.019f):
               p==16?-.021f:(p==8?-.095f:(p==7?-.089f:-.074f)));
           int anchor=peak>=first?peak-5:end-20;
           if(anchor<end-36)anchor=end-36;
           if(anchor<first)anchor=first;
           float inv=1.f/(end-first),slope=1.f/fmaxf(6,end-anchor-2);
           float lead=(p==8?.085f:yesno?.024f:.048f)+inherited;
           float scale=mood.drive*sty->range*(p==8?1.13f:(continuing&&words<2?.83f:1.f));
           // Band-limited, low-depth variation follows the voiced envelope.
           // Seed and phase are request-local, so scheduling cannot alter delivery.
           float a=0,b=0;
           // Time-warp the performance to this phrase. Anchor its high point to
           // the final stressed syllable on a short clause. Reduce shape transfer
           // on questions so their closing movement remains intelligible.
           float actorMix=effect6*(p==7 && !style6 && !manual6?.57f:1.f);
           float centered=0.f,weights=0.f;
           for(int z=first;z<end;z+=3){
              float w=ramp((harm[z*98]+3.4f)*.75f);
              centered+=w*pitch[z];weights+=w;
           }
           centered=weights>.1f?centered/weights:0.f;
           float pivot=peak>=0?fminf(.82f,fmaxf(.38f,(peak-first)*inv)):.55f;
           float bendA=.58f/pivot,bendB=.42f/(1.f-pivot);
           float traceDepth=actorMix*(syllables>2?1.f:.78f);
           for(int t=first;t<end;t++){
                if(t<12)continue;
                if(!style6&&!manual6){
                    // Native contours and timbre. Use the NAMAK smooth taper to
                    // keep short phrases from sounding accented throughout.
                    float u=(t-first)*inv;
                    float envelope=focus7[(int)(1024.f*u)];
                    float voiced=ramp((harm[t*98]+3.6f)*.72f);
                    float weight=voiced*ramp((t-12)*.125f);
                    float center=peak<0?0:ramp(1.f-fabsf((float)(t-peak))*.05f);
                    float lift=envelope*(.011f*accent[t]+.005f*center);
                    float tail=ramp((t-anchor)*slope);
                    // Give a question space to rise if the model has not
                    // already produced a strong rise. Limit other interventions.
                    float tilt=close*tail*(yesno?.22f:.08f);
                    float cue=mood.onset*.14f*envelope;
                    pitch[t]+=amount6*weight*(lift+tilt+cue);
                    // Shape voiced harmonics without changing duration or local F0.
                    float early=early8[(int)(1024.f*u)];
                    float *h=harm+t*98,*q=noise+t*36;
                    float tint=amount6*weight*(-.16f)*(.60f+.35f*tail+.14f*early);
                    h[1]+=tint;h[2]-=.56f*tint;h[3]+=.11f*tint;
                    float soft=amount6*weight*(1.f-.42f*tail)*(-.10f);
                    for(int b=32;b<36;b++)q[b]+=soft;
                    continue;
                }
                if(((t-first)&7)==0){
                    a=b;shape_seed=1664525u*shape_seed+1013904223u;
                    b=((int)(shape_seed>>16)-32768)*(1.f/32768.f);
                }
                float grain=a+(b-a)*ramp(((t-first)&7)*.125f);
                float blend=ramp((t-12)*.125f)*ramp((t-first+3)*.13f);
                float u=(t-first)*inv,tail=ramp((t-anchor)*slope);
                float center=peak<0?0:ramp(1.f-fabsf((float)(t-peak))*.055f);
                float lift=(accent[t]*(.94f-.34f*u)+center*.39f)*sty->stress;
                float *h=harm+t*98,*q=noise+t*36;
                float voice=ramp((h[0]+3.6f)*.72f);
                float bend=lead*(1-u)-.040f*u*sty->fall+close*tail;
                // Keep the speaker's own intonation. Tame isolated high peaks.
                float delta=sty->level+mood.onset*(1-u)+mood.terminal*u-.060f+scale*bend+.082f*lift+.008f*grain*voice;
                delta-=.22f*fmaxf(0,pitch[t]-.38f);
                int index=(int)(1024.f*u);
                float phase=(u<pivot?u*bendA:.58f+(u-pivot)*bendB);
                float at6=(syllables>8?.79f:.48f)*u+(syllables>8?.21f:.52f)*phase;
                float guide=interp6(take6->pitch,at6)*.057762265f;
                float dynamics=interp6(take6->energy,at6)*.093f;
                float presence=voice*(.73f+.27f*arch6[index]);
                float live=traceDepth*(.71f+.29f*presence);
                // Keep the local consonant/vowel microprosody. Adjust the slower
                // register, amount of movement and the shape of the release.
                float centeredF0=fminf(.40f,fmaxf(-.40f,pitch[t]-centered));
                float turn=guide-.53f*centeredF0;
                float relax6=.65f*arch6[index]+.35f*late6[index];
                float drop=.024f+.12f*fmaxf(0.f,centered-.17f);
                delta+=live*turn-drop-.015f*relax6+.012f*lift;
                pitch[t]+=blend*fminf(.325f,fmaxf(-.396f,delta));
                float gain=blend*sty->gain*(mood.energy+.216f*lift-.122f*tail-.053f*u-.040f+.014f*grain*voice);
                // Gentle low-frequency warmth at lower intensity. Preserve
                // consonants and let the noise-to-harmonic ratio rise on releases.
                gain+=blend*live*(dynamics+volume6[kind6]);
                float glottal=blend*live*voice;
                h[1]+=glottal*tilt6[kind6];
                float relax=blend*voice*(.80f+(1-lift)*.35f+.55f*tail);
                h[1]+=.097f*relax;
                h[2]-=.049f*relax;
                h[0]-=.016f*relax;
                for(int r=0;r<2;r++)h[96+r]+=gain;
                for(int r=0;r<4;r++)q[32+r]+=.72f*gain+glottal*texture6[kind6]+relax*(.016f+.088f*tail);
           }
           group_age+=end-first;
           int pause=k;
           if(k==0&&i+1<(int)count&&id[i+1]==2)pause=d[i+1];
           if(pause>=15 && end+pause<=(int)n && inhale(end,end+pause,!continuing,noise)){
               breaths++;group_age=0;
           }
           inherited=close*.26f+(continuing?-.018f:.004f);
           carry=inherited;
           focus+=peak>=0;
        }
        first=at+k;end=first;token=i+1;words=0;peak=-1;prev=-60;syllables=0;
    }
    at+=k;
 }
 if(audit)fprintf(stderr,"phrases=%d breaths=%d intent=%d\n",focus,breaths,intent);
}
