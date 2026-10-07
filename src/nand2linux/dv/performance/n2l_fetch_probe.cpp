// #354 optional passive VPI collector; no stimulus or hardware changes.
// Owner: wiki/src/nand2linux/perf/studies/354.md. GPI_EXTRA loads
// register_probe into the existing simulator. Collect at falling-edge
// read-only synchronization, before the next rising-edge counter update.
// Records: 12 little-endian u32 words on the supported x86 Linux hosts;
// decoded and scored by tools/perf_models/fetch_buffer.py. The five origin
// IDs mirror FE-bubble movement through the existing CPI tracker. A missing
// signal or an unmapped charged bubble fails the run rather than guessing.
#include <vpi_user.h>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <string>
#include <map>
#include <array>
static std::map<std::string,vpiHandle> hs;
static std::string root;
static FILE* out;
static uint32_t ids[5]={},born=0,oldpc=~0u;
static uint32_t get(const std::string& path) {
 auto it=hs.find(path);
 if(it==hs.end()) {
  auto h=vpi_handle_by_name(const_cast<char*>((root+"."+path).c_str()),nullptr);
  if(!h){fprintf(stderr,"fetch354 missing %s.%s\n",root.c_str(),path.c_str());abort();}
  it=hs.emplace(path,h).first;
 }
 s_vpi_value v{};v.format=vpiIntVal;vpi_get_value(it->second,&v);return uint32_t(v.value.integer);
}
static uint32_t ic(const char* n){return get(std::string("u_fixture.u_n2l_soc.u_rv_icache.")+n);}
static uint32_t fe(const char* n){return get(std::string("u_fixture.u_n2l_soc.u_rv_cpu.u_rv_if.")+n);}
static uint32_t cp(const char* n){return get(std::string("g_telemetry.u_cpi.")+n);}
static PLI_INT32 snapshot(p_cb_data) {
 if(get("rst")){for(auto& x:ids)x=0;return 0;}
 if(get("perf_stopped"))return 0;
 uint32_t cyc=get("cycles"),phase=get("perf_phase");
 uint32_t cls=get("perf_class"),sub=get("g_telemetry.cycle_sub");
 uint32_t charged=(cls==3||cls==6)&&get("perf_en")?ids[4]:0;
 if((cls==3||cls==6)&&get("perf_en")&&!charged){fprintf(stderr,"fetch354 unmapped FE %u\n",cyc);abort();}
 uint32_t next[5];for(int i=0;i<5;i++)next[i]=ids[i];
 uint32_t birth=0;
 if(cp("fetch_redirect_Q100H"))next[0]=0;
 else if(cp("ready_Q101H")) {
  auto n=cp("n101");
  if(n==3||n==6){birth=++born;next[0]=birth;}else next[0]=0;
 }
 if(cp("advance_Q102H"))next[1]=cp("flush_Q101H")||cp("instruction_valid_Q101H")?0:ids[0];
 if(cp("pipe_advance")){
  next[2]=cp("next_ctrl_valid_Q103H")||cp("ctrl_valid_Q102H")?0:ids[1];
  next[3]=cp("ctrl_valid_Q103H")?0:ids[2];
  next[4]=cp("ctrl_valid_Q104H")?0:ids[3];
 }
 for(int i=0;i<5;i++)ids[i]=next[i];
 uint32_t line=ic("fetch_line"),pc=fe("pc_Q100H");
 uint32_t flags=ic("fetch_consumed")|(ic("demand_issue")<<1)|(ic("prefetch_issue")<<2)|(ic("buf_write")<<3)|
 (ic("invalidate")<<4)|(fe("fetch_redirect_Q100H")<<5)|(fe("btb_taken_Q100H")<<6)|
 (cp("fetch_xlate_ready_Q100H")<<7)|(ic("buf_hit_any")<<8)|(ic("cache_ready")<<9)|
 (ic("ready_Q101H")<<10)|(uint32_t(birth!=0)<<11)|(uint32_t(pc!=oldpc)<<12)|
 (ic("last_consumed_Q1H")<<13)|(ic("last_lookup_Q1H")<<14)|(ic("fill_lands")<<16)|
 (uint32_t(fe("fetch_fault_Q100H") || !fe("valid_Q100H"))<<18);
 if(birth||charged||(flags&(63|(1<<13)))||pc!=oldpc){
  uint32_t row[12]={cyc,phase,flags,line,ic("fetch_word"),pc,fe("btb_target_Q100H"),ic("buf_write_line"),birth,charged,(cls<<8)|sub,ic("last_fetch_line_Q1H")};
  if(fwrite(row,sizeof(row),1,out)!=1)abort();
 }
 oldpc=pc;return 0;
}
static PLI_INT32 clock_change(p_cb_data) {
 if(get("clk"))return 0;
 s_vpi_time time{};time.type=vpiSimTime;
 s_cb_data cb{};cb.reason=cbReadOnlySynch;cb.cb_rtn=snapshot;cb.time=&time;
 vpi_register_cb(&cb);return 0;
}
static PLI_INT32 end(p_cb_data){if(out)fclose(out);out=nullptr;return 0;}
static PLI_INT32 setup(p_cb_data){
 for(auto n:{"TOP.n2l_perf_fixture","n2l_perf_fixture"}){
  if(vpi_handle_by_name(const_cast<char*>((std::string(n)+".clk").c_str()),nullptr)){root=n;break;}
 }
 if(root.empty()){fprintf(stderr,"fetch354 top missing\n");abort();}
 out=fopen("fetch354.bin","wb");if(!out)abort();setvbuf(out,nullptr,_IOFBF,1<<20);
 s_cb_data cb{};cb.reason=cbValueChange;cb.cb_rtn=clock_change;
 cb.obj=vpi_handle_by_name(const_cast<char*>((root+".clk").c_str()),nullptr);
 vpi_register_cb(&cb);
 s_cb_data done{};done.reason=cbEndOfSimulation;done.cb_rtn=end;vpi_register_cb(&done);return 0;
}
extern "C" void register_probe(){
 s_cb_data cb{};cb.reason=cbStartOfSimulation;cb.cb_rtn=setup;vpi_register_cb(&cb);
}
