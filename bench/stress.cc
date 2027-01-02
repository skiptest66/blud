// Random traffic against bench/app that checks the status, length and every byte of each reply, and calls a connection
// that gets nothing for 6 s a hang: pipelining, tiny segments, pauses, bodies, helpers, files, slow readers, half
// closes and aborts. Run it after a change to the event loop. A 503 or an early close can also be a limit of the
// server that was reached: raise it and run the same SEED again. Mode 2 asks for small replies only.
//     c++ -O2 -std=c++20 -o stress bench/stress.cc
// PORT with a `/` in it is the path of a Unix socket, for both.
//     app PORT WORKERS 60 4 DIR &  stress PORT CONNS SECONDS SEED [MODE: 1 no big files, 2 small only, 8 reads refusals fast]
// DIR has f1, f60k, f300k and f3m of 1, 60000, 300000 and 3000000 bytes, byte i being i*7 + (i>>8)*13 + (i>>16)*31:
//     python3 -c "for n,l in ('f1',1),('f60k',60000),('f300k',300000),('f3m',3000000): open('DIR/'+n,'wb').write(bytes((i*7+(i>>8)*13+(i>>16)*31)&255 for i in range(l)))"
#include <bits/stdc++.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/ioctl.h>
#include <signal.h>
using namespace std;
typedef unsigned char u8; typedef long long ll;
static mt19937_64 R; static ll rnd(ll n){return n<=0?0:(ll)(R()%n);}
static ll now(){timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000LL+t.tv_nsec;}
enum Body{TEXT,GEN,FILEB,XS};
struct Exp{int status; Body b; string text; unsigned seed; ll len; bool interim; string what;};
static inline u8 gen(unsigned seed,ll i){return (u8)((i*131+(i>>8)*17+seed*7+(i>>15))&255);}
static inline u8 fb(ll i){return (u8)((i*7+(i>>8)*13+(i>>16)*31)&255);}
struct Conn{
  int fd=-1; string out; size_t at=0; vector<pair<size_t,size_t>> barrier; // (out offset, replies needed)
  size_t bar=0; deque<Exp> exp; size_t done=0,total=0; string in; bool head=true; ll blen=0,bgot=0; Exp cur;
  ll nextSend=0,nextRead=0,last=0; int end=0; /*0 half close,1 conn close,2 abrupt,3 refused,4 half close glued*/
  bool shut=false,slow=false; int segmode=0; ll n=0; size_t abruptAt=0; int id; bool opened=false; deque<string> hist; bool sendDead=false;
};
static int port,mode; static const char*path=0; static map<string,ll> cnt; static ll bytesIn=0,replies=0,conns=0; static int fails=0;
static void fillreq(Conn&c){
  c.out.clear();c.at=0;c.barrier.clear();c.bar=0;c.exp.clear();c.done=0;c.total=0;c.in.clear();c.head=true;c.shut=false;c.hist.clear();c.sendDead=false;
  int k=rnd(10); c.end = k<5?0:k<6?4:k<8?1:k<9?2:3;
  c.segmode=rnd(6); c.slow=rnd(8)==0; if((mode&8)&&c.end==3)c.slow=false;
  int reqs = 1+rnd(rnd(3)?12:120); int bstyle=rnd(4);
  size_t need=0; ll big=0;
  for(int i=0;i<reqs;i++){
    bool lastr=i==reqs-1; string cc=(lastr&&c.end==1)?"Connection: close\r\n":""; if(lastr&&c.end==3) break;
    int t=rnd(100); Exp e; e.status=200;e.interim=false;e.seed=0;e.len=0; string q;
    if((mode&2)) t=rnd(62);
    if(t<15){q="GET / HTTP/1.1\r\nHost: x\r\n"+cc+"\r\n";e.b=TEXT;e.text="ok";e.what="root";}
    else if(t<45){string v=to_string(R()%1000000007);q="GET /users/"+to_string(rnd(999))+"/posts/"+v+" HTTP/1.1\r\nHost: x\r\n"+cc+(rnd(6)==0?"X-Pad: "+string(rnd(3000),'p')+"\r\n":"")+"\r\n";e.b=TEXT;e.text=v;e.what="post";}
    else if(t<52){q="GET /pass HTTP/1.1\r\nHost: x\r\n"+cc+"\r\n";e.b=TEXT;e.text="ok";e.what="pass";}
    else if(t<56){q="GET /slow/"+to_string(rnd(3))+" HTTP/1.1\r\nHost: x\r\n"+cc+"\r\n";e.b=TEXT;e.text="ok";e.what="slow";}
    else if(t<84){
      bool pass=rnd(3)==0; ll n; int z=rnd(10); if((mode&2)) z=rnd(6);
      if(z<4)n=rnd(300); else if(z<6)n=rnd(5000); else if(z<7) n=rnd(70000); else if(z<8) n=16384*(1+rnd(6)); else if(z<9) n=rnd(300000); else n=rnd(1048576);
      if(big>2500000)n=rnd(300); big+=n;
      unsigned s=R()%1000003; bool ch=rnd(3)==0; bool ex=rnd(8)==0;
      string h="POST /"+string(pass?"pass":"echo")+" HTTP/1.1\r\nHost: x\r\n"+cc; string b;
      if(ex)h+="Expect: 100-continue\r\n";
      if(!ch){ h+="Content-Length: "+to_string(n)+"\r\n";
        if(z==7||rnd(5)==0){ // whole request an exact multiple of 16384
          ll tot=h.size()+2+n; ll pad=(16384-tot%16384)%16384; if(pad>=10&&pad<9000){h+="X-P: "+string(pad-7,'q')+"\r\n";} }
        h+="\r\n"; b.resize(n);for(ll j=0;j<n;j++)b[j]=gen(s,j); }
      else { h+="Transfer-Encoding: chunked\r\n\r\n"; ll j=0; while(j<n){ll m=min(n-j,1+rnd(rnd(3)?9000:40000)); char t2[32];sprintf(t2,"%llx%s\r\n",m,rnd(9)?"":";a=b");b+=t2;for(ll q2=0;q2<m;q2++)b+=(char)gen(s,j+q2);b+="\r\n";j+=m;} b+="0\r\n";if(rnd(5)==0)b+="T: v\r\n";b+="\r\n"; }
      if(ex&&b.size()){ // barrier behind the head: the interim only comes if the server sees the head alone
        // all earlier replies first, so that the head is last in the buffer
        c.barrier.push_back({c.out.size(),c.total}); c.out+=h; Exp in; in.status=100;in.interim=true;in.b=TEXT;in.len=0;in.seed=0;in.what="100";c.exp.push_back(in);c.total++;c.barrier.push_back({c.out.size(),c.total}); q=b;
      } else q=h+b;
      e.b=GEN;e.seed=s;e.len=n;e.what=string(pass?"pass":"echo")+(ch?"-chunked":"")+(ex?"-expect":"");
    } else if(t<90){ ll kb=rnd(257);if(big>4000000)kb=1;big+=kb*1024; q="GET /copy/"+to_string(kb)+" HTTP/1.1\r\nHost: x\r\n"+cc+"\r\n";e.b=XS;e.len=kb*1024;e.what="copy";}
    else { const char*nm[]={"f1","f60k","f300k","f3m"};ll ln[]={1,60000,300000,3000000};int w=rnd(20)==0?3:rnd(3); if((mode&1)&&w==3)w=2; if(big>6000000)w=0; big+=ln[w]; bool later=rnd(3)==0;
      q=string("GET /file")+(later?"-later":"")+"/"+nm[w]+" HTTP/1.1\r\nHost: x\r\n"+cc+"\r\n";e.b=FILEB;e.len=ln[w];e.what=later?"filelater":"file";}
    c.out+=q; c.exp.push_back(e);c.total++; cnt[e.what]++;
    if(bstyle==0||(bstyle==1&&rnd(4)==0)||(bstyle==2&&rnd(20)==0)) c.barrier.push_back({c.out.size(),c.total});
  }
  if(c.end==3){ Exp e; e.b=TEXT;e.interim=false;e.seed=0;e.len=-1; int w=rnd(3);
    if(w==0){c.out+="GET / HTTP/1.1\r\nHost : x\r\n\r\n";e.status=400;}
    else if(w==1){c.out+="POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 2000000\r\n\r\n"+string(rnd(600000),'z');e.status=413;}
    else {c.out+="GET /"+string(17000+rnd(3)*16384,'u');e.status=431;}
    e.what="refused"+to_string(e.status);c.exp.push_back(e);c.total++;cnt[e.what]++; }
  if(c.end==2) c.abruptAt=rnd(c.out.size()+1);
}
static void dial(Conn&c){
  c.fd=socket(path?AF_UNIX:AF_INET,SOCK_STREAM,0); int one=1; if(!path)setsockopt(c.fd,IPPROTO_TCP,TCP_NODELAY,&one,4);
  if(c.slow){int b=4096;setsockopt(c.fd,SOL_SOCKET,SO_RCVBUF,&b,4);}
  sockaddr_in a{};a.sin_family=AF_INET;a.sin_port=htons(port);a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
  sockaddr_un u{};u.sun_family=AF_UNIX;if(path)strncpy(u.sun_path,path,sizeof u.sun_path-1);
  if(path?connect(c.fd,(sockaddr*)&u,sizeof u):connect(c.fd,(sockaddr*)&a,sizeof a)){cnt["refused-connect"]++;c.end=9;c.last=now()+(ll)1e15;c.out.clear();c.barrier.clear();c.exp.clear();close(c.fd);c.fd=-1;return;}
  fcntl(c.fd,F_SETFL,O_NONBLOCK); c.last=now();c.nextSend=c.nextRead=0;conns++;
}
static void restart(Conn&c){if(c.fd>=0)close(c.fd);fillreq(c);dial(c);}
static void fail(Conn&c,const string&why){
  int q=0;ioctl(c.fd,FIONREAD,&q); sockaddr_in me{};socklen_t l=sizeof me;getsockname(c.fd,(sockaddr*)&me,&l);
  printf("FAIL conn=%d lport=%d %s: sent %zu/%zu replies %zu/%zu bar=%zu end=%d shut=%d seg=%d slow=%d inq=%d next=%s\n",c.id,ntohs(me.sin_port),why.c_str(),c.at,c.out.size(),c.done,c.total,c.bar,c.end,c.shut,c.segmode,c.slow,q,c.head?(c.exp.size()?c.exp[0].what.c_str():"-"):c.cur.what.c_str());
  for(auto&h:c.hist)printf("   %s\n",h.c_str());
  if(why=="HANG"&&!path){char b[200];sprintf(b,"ss -tnoi 'sport = :%d or dport = :%d'",ntohs(me.sin_port),ntohs(me.sin_port));fflush(stdout);(void)!system(b);}
  fflush(stdout);fails++; if(fails>=5)exit(1); restart(c);
}
static void note(Conn&c,string s){if(c.hist.size()>11)c.hist.pop_front();c.hist.push_back(to_string(now()/1000%100000000)+" "+s);}
static bool step(Conn&c,ll t){if(c.fd<0)return false; // true if did something
  bool did=false;
  // send
  if(t>=c.nextSend&&!c.shut&&!c.sendDead){
    size_t lim=c.out.size(); while(c.bar<c.barrier.size()&&c.done>=c.barrier[c.bar].second)c.bar++;
    if(c.bar<c.barrier.size())lim=min(lim,max(c.barrier[c.bar].first,c.at));
    if(c.end==2&&c.at>=c.abruptAt){ if(rnd(2)){linger l{1,0};setsockopt(c.fd,SOL_SOCKET,SO_LINGER,&l,sizeof l);} restart(c);return true;}
    if(c.at<lim){
      size_t n; switch(c.segmode){case 0:n=lim;break;case 1:n=1+rnd(60);break;case 2:n=1+rnd(1500);break;case 3:n=16384;break;case 4:n=1+rnd(40000);break;default:n=1+rnd(rnd(2)?30:300000);}
      if(c.segmode==1&&c.out.size()>60000)n+=rnd(4000);
      n=min(n,lim-c.at); if(c.end==2)n=min(n,c.abruptAt-c.at);
      ssize_t r=send(c.fd,c.out.data()+c.at,n,MSG_NOSIGNAL);
      if(r>0){c.at+=r;c.last=t;did=true;note(c,"send "+to_string(r)+" to "+to_string(c.at));
        int p=rnd(20); c.nextSend = p<12?0:p<17?t+rnd(60000):p<19?t+rnd(1000000):t+rnd(8000000);
        if(c.end==4&&c.at==c.out.size()){shutdown(c.fd,SHUT_WR);c.shut=true;note(c,"fin glued");}
      } else if(r<0&&errno!=EAGAIN){ if(c.end==3)c.sendDead=true; else {fail(c,string("send: ")+strerror(errno));return true;} }
    } else if(c.at==c.out.size()&&(c.end==0||c.end==4)){ if(rnd(2)==0||c.exp.empty()){shutdown(c.fd,SHUT_WR);c.shut=true;c.last=t;note(c,"fin");did=true;} else c.nextSend=t+rnd(300000); }
  }
  // read
  if(t>=c.nextRead){
    static char b[262144]; size_t want=c.slow?1+rnd(8000):sizeof b; ssize_t r=recv(c.fd,b,want,0);
    if(r==0){ note(c,"eof"); if(c.done==c.total&&c.in.empty()&&c.head&&(c.shut||c.end==1||c.end==3)){restart(c);return true;} fail(c,"early EOF");return true;}
    if(r<0){ if(errno!=EAGAIN){ if(c.end==3&&c.done==c.total){cnt["rst-after-refusal"]++;restart(c);return true;} if(c.end==3)cnt["RST-before-refusal"]++; fail(c,string("recv: ")+strerror(errno));return true;} }
    else { did=true;c.last=t;bytesIn+=r; note(c,"recv "+to_string(r)); if(c.slow)c.nextRead=t+rnd(400000);
      ssize_t p=0; while(p<r){
        if(c.head){ c.in+=b[p++]; size_t m=c.in.size(); if(m>=4&&!memcmp(c.in.data()+m-4,"\r\n\r\n",4)){
            if(c.exp.empty()){fail(c,"reply too many");return true;}
            int st=atoi(c.in.c_str()+9); Exp e=c.exp.front();
            if(e.interim&&st!=100){ fail(c,"no 100, got "+c.in);return true; }
            if(st!=e.status){fail(c,"status "+to_string(st)+" want "+to_string(e.status));return true;}
            c.exp.pop_front(); c.cur=e; if(e.interim){c.in.clear();c.done++;continue;}
            size_t x=c.in.find("Content-Length:"); if(x==string::npos){fail(c,"no length");return true;} c.blen=atoll(c.in.c_str()+x+15); c.bgot=0;
            ll w=e.b==TEXT?(ll)e.text.size():e.len; if(e.len!=-1&&w!=c.blen){fail(c,"length "+to_string(c.blen)+" want "+to_string(w));return true;}
            c.in.clear();c.head=false; if(c.blen==0){c.head=true;c.done++;replies++;}
        } } else {
          ll m=min((ll)(r-p),c.blen-c.bgot); bool ok=true;
          for(ll j=0;j<m&&ok;j++){u8 g=b[p+j];ll i=c.bgot+j; if(c.cur.len==-1)continue; switch(c.cur.b){case TEXT:ok=g==(u8)c.cur.text[i];break;case GEN:ok=g==gen(c.cur.seed,i);break;case FILEB:ok=g==fb(i);break;case XS:ok=g=='x';}}
          if(!ok){fail(c,"wrong body");return true;}
          p+=m;c.bgot+=m; if(c.bgot==c.blen){c.head=true;c.done++;replies++;}
        } } }
  }
  if(t-c.last>6000000000LL){fail(c,"HANG");return true;}
  return did;
}
int main(int n,char**a){
  if(strchr(a[1],'/'))path=a[1];else port=atoi(a[1]);
  int C=atoi(a[2]);double S=atof(a[3]);R.seed(atoll(a[4]));mode=n>5?atoi(a[5]):0; signal(SIGPIPE,SIG_IGN);
  vector<Conn> v(C); for(int i=0;i<C;i++){v[i].id=i;restart(v[i]);}
  ll end=now()+(ll)(S*1e9);
  while(now()<end){bool did=false;for(auto&c:v)did|=step(c,now()); if(!did)usleep(20);}
  printf("fails=%d conns=%lld replies=%lld MB=%lld |",fails,conns,replies,bytesIn>>20);for(auto&k:cnt)printf(" %s=%lld",k.first.c_str(),k.second);puts("");
  return fails?1:0;
}
