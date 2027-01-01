#ifdef __ANDROID__
#include <jni.h>
JNIEXPORT jstring JNICALL Java_org_namak_namaktts_MainActivity_runNative(
    JNIEnv *env,jobject self,jstring data,jstring input,jstring output,jstring style){
    const char *a=(*env)->GetStringUTFChars(env,data,NULL);
    const char *b=(*env)->GetStringUTFChars(env,input,NULL);
    const char *c=(*env)->GetStringUTFChars(env,output,NULL);
    const char *d=(*env)->GetStringUTFChars(env,style,NULL);
    const char *err=speech(a,b,c,d);
    (*env)->ReleaseStringUTFChars(env,data,a);
    (*env)->ReleaseStringUTFChars(env,input,b);
    (*env)->ReleaseStringUTFChars(env,output,c);
    (*env)->ReleaseStringUTFChars(env,style,d);
    return (*env)->NewStringUTF(env,err?err:"");
}
#else
#ifdef _WIN32
#include <windows.h>
#endif
int main(int argc,char **argv){
    if(argc==2 && strcmp(argv[1],"--version")==0){
        printf("NamakTTS %s\n",NAMAKTTS_VERSION);
        return 0;
    }
    const char *usage = "namaktts message.txt speech.wav [--style NAME | NAME]";
    const char *style = "natural";
    if (argc == 5 && strcmp(argv[3], "--style") == 0) style = argv[4];
    else if (argc == 4) style = argv[3];
    else if (argc != 3) { fprintf(stderr, "%s\n", usage); return 2; }
    const char *names[] = {"natural", "calm", "happy", "serious", "excited",
                           "sad", "angry", "afraid", "disgusted"};
    size_t i = 0;
    while (i < 9 && strcmp(style, names[i]) != 0) ++i;
    if (i == 9) { fprintf(stderr, "Unknown style: %s\n", style); return 2; }
    const char *err = speech(".", argv[1], argv[2], style);
    if(err){fprintf(stderr,"%s\n",err);return 1;}
    printf("Saved %s\n",argv[2]);return 0;
}
#endif
