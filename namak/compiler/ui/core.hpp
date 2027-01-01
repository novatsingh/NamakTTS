// A view is a sequence of typed controls. The host stores state between calls.
#include <algorithm>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>
namespace namak {
using Str = std::string;
using U = std::uint64_t;
using Action = Str(*)(Str);
struct Control {
    Str kind, text, detail;
    Action action;
};
static Str state;
static std::vector<Control> controls;
static void add(Str kind, Str text, Str detail={}, Action action=nullptr) {
    if(controls.size() >= 512) throw std::runtime_error("Too many controls");
    controls.push_back({kind,text,detail,action});
}
static Str ui_state() {return state;}
static void ui_title(Str s) {add("title",s);}
static void ui_text(Str s) {add("text",s);}
static void ui_metric(Str s,Str unit) {add("metric",s,unit);}
static void ui_progress(U n,U total) {
    if(!total) throw std::runtime_error("Expected a positive goal");
    add("progress",std::to_string(int(100.0*(double)std::min(n,total)/total)));
}
static void ui_action(Str label,Str value,Action fn) {add("action",label,value,fn);}
static void ui_button(Str label,Str value,Action fn) {add("button",label,value,fn);}
static bool is_u64(Str s) {
    if(s.empty() || s.find_first_not_of("0123456789")!=Str::npos) return false;
    auto start=s.find_first_not_of('0');
    if(start==Str::npos) return true;
    auto len=s.size()-start;
    return len<20 || (len==20 && s.compare(start,len,"18446744073709551615")<=0);
}
static U parse_u64(Str s) {
    if(!is_u64(s)) throw std::runtime_error("Invalid integer");
    return std::stoull(s);
}
static Str decimal(U n) {return std::to_string(n);}
static U len(Str s) {return s.size();}
static U chars(Str s) {
    U count=0;
    for(unsigned char c:s) count+=(c&192)!=128;
    return count;
}
static U minimum(U a,U b){return std::min(a,b);}
static U maximum(U a,U b){return std::max(a,b);}
static U checked_add(U a,U b){
    if(a>UINT64_MAX-b)throw std::overflow_error("checked_add: u64 overflow");
    return a+b;
}
static U checked_sub(U a,U b){
    if(a<b)throw std::overflow_error("checked_sub: u64 overflow");
    return a-b;
}
static U checked_mul(U a,U b){
    if(b && a>UINT64_MAX/b)throw std::overflow_error("checked_mul: u64 overflow");
    return a*b;
}
static U divide(U a,U b){if(!b)throw std::runtime_error("Division by zero");return a/b;}
static U modulo(U a,U b){if(!b)throw std::runtime_error("Division by zero");return a%b;}
static bool contains(Str s,Str part){return s.find(part)!=Str::npos;}
static bool starts_with(Str s,Str part){return s.compare(0,part.size(),part)==0;}
static bool ends_with(Str s,Str part){return s.size()>=part.size() && s.compare(s.size()-part.size(),part.size(),part)==0;}
static void fn_main();
static void draw(Str saved) {
    state=saved;
    controls.clear();
    fn_main();
}
static void press(size_t i) {
    auto c=controls.at(i);
    if(!c.action) throw std::runtime_error("Missing action");
    draw(c.action(c.detail));
}
