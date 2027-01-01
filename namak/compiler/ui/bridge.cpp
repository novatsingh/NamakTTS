#include <jni.h>
using namespace namak;
static Str bytes(JNIEnv *env,jbyteArray raw) {
    Str s(env->GetArrayLength(raw),0);
    if(!s.empty()) env->GetByteArrayRegion(raw,0,s.size(),reinterpret_cast<jbyte*>(s.data()));
    return s;
}
extern "C" JNIEXPORT jobjectArray JNICALL
Java_org_namak_runtime_MainActivity_render(JNIEnv *env,jobject,jbyteArray raw,jint index) {
    try {
        if(index<0) draw(bytes(env,raw)); else press(index);
        auto rows=env->NewObjectArray(1+3*controls.size(),env->FindClass("[B"),nullptr);
        int pos=0;
        auto put=[&](const Str& s) {
            auto value=env->NewByteArray(s.size());
            if(!s.empty())env->SetByteArrayRegion(value,0,s.size(),reinterpret_cast<const jbyte*>(s.data()));
            env->SetObjectArrayElement(rows,pos++,value);
            env->DeleteLocalRef(value);
        };
        put(state);
        for(auto& c:controls){put(c.kind);put(c.text);put(c.detail);}
        return rows;
    } catch(const std::exception& e) {
        env->ThrowNew(env->FindClass("java/lang/IllegalStateException"),e.what());
        return nullptr;
    }
}
