from pathlib import Path
import re,subprocess as sp
s=Path('generated/whole.ll').read_text()
s=re.sub(r'^@llvm.global_ctors = .*','',s,flags=re.M)
s=re.sub(r' "(target-cpu|target-features|tune-cpu|probe-stack|stack-probe-size)"="[^"]*"','',s)
def body(name,value):
 global s
 s,num=re.subn(r'^(define [^\n@]*@'+name+r'[^\n]*\{)\n.*?^}',r'\1\n'+value+'\n}',s,flags=re.M|re.S)
 assert num,name
body('__blood_(?:trap_|rt_trap|fail_report)','call void @speech_error()\nunreachable')
body('__blood_(?:rt_thread_init|arena_thread_attach)','ret void')
body('"blood\\$std.rt.rt_sanitize_flags\\$','ret i64 0')
body(r'"blood\$std.rt.(?:lockdep_maybe_on|lockdep_active_tls|lockdep_maybe_retire|slab_cacheable|slab_cacheable_small)\$','ret i1 false')
body(r'"blood\$std.rt.(?:lockdep_dispatch|lockdep_before_lock|lockdep_read_id_key|lockdep_before_lock_id)\$','ret i64 0')
body(r'"blood\$std.rt.(?:lockdep_after_acquire|lockdep_on_unlock|lockdep_retire_if_ready)\$','ret i8 0')
body(r'"blood\$std.rt.(?:rt_guard_free|block_fresh_guarded|buf_free_sized_rare_sentinel)\$','call void @speech_error()\nunreachable')
body('__blood_blame','ret void')
body(r'"blood\$std.rt.(?:maybe_tune_glibc_mmap|wake_one_u32|wake_all_u32)\$','ret i8 0')
body(r'"blood\$std.sync.mutex_lock_slow_inner\$','call void @speech_error()\nunreachable')
body(r'"blood\$std.rt.rt_page_bytes\$','ret i64 4096')
s+='\ndeclare void @speech_error() noreturn\n'
Path('generated/port.ll').write_text(s)
sp.run(['opt','-internalize-public-api-list=synthesize','-passes=internalize,globaldce,default<O1>,globaldce','generated/port.ll','-o','generated/port.bc'],check=True)
