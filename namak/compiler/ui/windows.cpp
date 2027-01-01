// Native Win32 controls with per-user local state.
#define NOMINMAX
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <commctrl.h>
#include <filesystem>
#include <fstream>
using namespace namak;
static bool testing=false;
static std::filesystem::path store;
static HFONT regular,heading,metric;
static HBRUSH paper;
static int offset=0,height=0;
static std::wstring wide(const Str& s){
    int n=MultiByteToWideChar(CP_UTF8,0,s.data(),(int)s.size(),nullptr,0);
    std::wstring out(n,0);
    MultiByteToWideChar(CP_UTF8,0,s.data(),(int)s.size(),out.data(),n);
    return out;
}
static void layout(HWND w){
    while(HWND child=GetWindow(w,GW_CHILD))DestroyWindow(child);
    RECT r;GetClientRect(w,&r);
    int y=20-offset;
    auto row=[&](LPCWSTR type,Str text,int h,HFONT font,int id=0,DWORD flags=0){
        HWND item=CreateWindowExW(0,type,wide(text).c_str(),WS_CHILD|WS_VISIBLE|flags,
            26,y,std::max(100,int(r.right)-52),h,w,(HMENU)(INT_PTR)id,GetModuleHandle(nullptr),nullptr);
        SendMessage(item,WM_SETFONT,(WPARAM)font,TRUE);
        y+=h+10;
        return item;
    };
    row(L"STATIC",appTitle,26,regular);
    for(size_t i=0;i<controls.size();++i){
        const auto& c=controls[i];
        if(c.kind=="title")row(L"STATIC",c.text,42,heading);
        else if(c.kind=="metric"){
            row(L"STATIC",c.text,68,metric);row(L"STATIC",c.detail,25,regular);
        }else if(c.kind=="progress"){
            HWND bar=row(PROGRESS_CLASSW,"",12,regular);
            SendMessage(bar,PBM_SETPOS,std::stoi(c.text),0);
        }else if(c.action){
            row(L"BUTTON",c.text,46,regular,100+(int)i,WS_TABSTOP|(c.kind=="action"?BS_DEFPUSHBUTTON:BS_PUSHBUTTON));
        }else row(L"STATIC",c.text,52,regular,0,SS_NOPREFIX);
    }
    height=y+offset;
    SCROLLINFO info={sizeof(SCROLLINFO),SIF_RANGE|SIF_PAGE|SIF_POS,0,height,(UINT)r.bottom,offset,0};
    SetScrollInfo(w,SB_VERT,&info,TRUE);
}
static LRESULT CALLBACK handle(HWND w,UINT msg,WPARAM wp,LPARAM lp){
    switch(msg){
    case WM_COMMAND:
        if(HIWORD(wp)==BN_CLICKED && LOWORD(wp)>=100){
            size_t i=LOWORD(wp)-100;
            if(i<controls.size() && controls[i].action){
                press(i);
                if(!testing)std::ofstream(store,std::ios::binary)<<state;
                offset=0;layout(w);
            }
        }
        return 0;
    case WM_CTLCOLORSTATIC:
        SetTextColor((HDC)wp,RGB(24,62,53));
        SetBkColor((HDC)wp,RGB(246,245,236));
        return (LRESULT)paper;
    case WM_MOUSEWHEEL:case WM_VSCROLL:{
        RECT r;GetClientRect(w,&r);
        int next=offset;
        if(msg==WM_MOUSEWHEEL)next-=GET_WHEEL_DELTA_WPARAM(wp)/2;
        else switch(LOWORD(wp)){
            case SB_LINEDOWN:next+=30;break;case SB_LINEUP:next-=30;break;
            case SB_PAGEDOWN:next+=r.bottom;break;case SB_PAGEUP:next-=r.bottom;break;
            case SB_THUMBTRACK:next=HIWORD(wp);break;
        }
        next=std::clamp(next,0,std::max(0,height-int(r.bottom)));
        ScrollWindow(w,0,offset-next,nullptr,nullptr);
        offset=next;SetScrollPos(w,SB_VERT,offset,TRUE);return 0;
    }
    case WM_DESTROY:PostQuitMessage(0);return 0;
    }
    return DefWindowProcW(w,msg,wp,lp);
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR cmd,int show){
    testing=std::wstring(cmd).rfind(L"--self-test=",0)==0;
    INITCOMMONCONTROLSEX init={sizeof(init),ICC_PROGRESS_CLASS};
    InitCommonControlsEx(&init);
    Str saved;
    if(!testing){
        wchar_t folder[32768]={};
        if(!GetEnvironmentVariableW(L"LOCALAPPDATA",folder,32768))return 1;
        store=std::filesystem::path(folder)/wide(appID);
        std::filesystem::create_directories(store);
        store/=L"state.txt";
        std::ifstream f(store,std::ios::binary);
        if(f)saved=Str(std::istreambuf_iterator<char>(f),{});
    }
    draw(saved);
    auto font=[](int h,int weight){return CreateFontW(-h,0,0,0,weight,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");};
    regular=font(18,400);heading=font(29,600);metric=font(56,600);
    paper=CreateSolidBrush(RGB(246,245,236));
    WNDCLASSW wc={};
    wc.lpfnWndProc=handle;wc.lpszClassName=L"NamakUI";wc.hInstance=instance;wc.hbrBackground=paper;
    wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
    RegisterClassW(&wc);
    HWND w=CreateWindowW(wc.lpszClassName,wide(appTitle).c_str(),WS_OVERLAPPED|WS_SYSMENU|WS_MINIMIZEBOX|WS_VSCROLL,
        CW_USEDEFAULT,CW_USEDEFAULT,478,std::min(706,GetSystemMetrics(SM_CYSCREEN)-60),nullptr,nullptr,instance,nullptr);
    if(!w)return 2;
    layout(w);
    ShowWindow(w,show);UpdateWindow(w);
    if(testing){
        for(size_t i=0;i<controls.size();++i)if(controls[i].action){
            HWND b=GetDlgItem(w,100+(int)i);
            if(!b)return 3;
            SendMessage(b,BM_CLICK,0,0);
            break;
        }
        return wide(state)==std::wstring(cmd).substr(12)?0:4;
    }
    MSG m;
    while(GetMessageW(&m,nullptr,0,0)>0){
        if(!IsDialogMessageW(w,&m)){TranslateMessage(&m);DispatchMessageW(&m);}
    }
    return 0;
}
