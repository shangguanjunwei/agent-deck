"""Small, local connection journals. No URL, address, header, user text or approval identifiers."""
import collections, json, os, re, socket, stat, sys, threading, time
from pathlib import Path
if __name__=='__main__':sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_link import storage

GAP = 9000
# Active file and one old file of each kind. Keep incidents longer than routine traffic.
LIMITS = {'events': 512*1024, 'polls': 2*1024*1024}
PROBE = re.compile(r'[a-f0-9]{16}')
PHONE_EVENTS = {
    'start':'应用启动', 'resume':'回到前台', 'pause':'离开前台',
    'screen_off':'手机熄屏', 'screen_on':'手机亮屏', 'network':'默认网络变化',
    'first':'首次连通', 'stalled':'刷新间隔过长', 'failed':'刷新失败', 'recovered':'通信恢复',
    'slow':'响应较慢', 'last_ok':'中断前最后成功', 'stale':'界面数据过期',
    'sample':'正常刷新', 'overflow':'离线记录达到上限'}
TRANSPORT = {'wifi':'Wi-Fi', 'mobile':'移动网络', 'ethernet':'有线', 'vpn':'VPN',
             'other':'其他网络', 'none':'无默认网络', 'unknown':'网络未知'}
PHASE = {'connect':'建立连接', 'write':'发送请求', 'read':'等候响应', 'body':'读取响应', 'decode':'解析响应', 'tls':'安全连接'}
CAUSE = {'timeout':'超时', 'refused':'连接被拒绝', 'route':'路由不可达', 'tls':'安全连接失败',
         'certificate':'电脑证书校验失败', 'auth':'需重新配对', 'http':'电脑返回错误',
         'invalid':'响应格式异常', 'reset':'连接关闭', 'io':'通信错误'}
def now():
    return time.time_ns() // 1000000

def clean_report(x):
    """Accept only fixed fields, enum values, numeric metadata and *new* ephemeral poll IDs."""
    if type(x) is not dict or set(x)-{'t','e','n','r','s','c','d','a','h'}:return None
    if not (type(x.get('t')) is int and 0<x['t']<10**13):return None
    if not (type(x.get('e')) is str and x['e'] in PHONE_EVENTS):return None
    if not (type(x.get('n')) is str and x['n'] in TRANSPORT):return None
    if 'r' in x and not (type(x['r']) is str and PROBE.fullmatch(x['r'])):return None
    for k,valid in (('s',PHASE),('c',CAUSE)):
        if k in x and not (type(x[k]) is str and x[k] in valid):return None
    for k,limit in (('d',10**12),('a',10**7),('h',599)):
        if k in x and not (type(x[k]) is int and 0<=x[k]<=limit):return None
    return dict(x)

def journal_files(folder,kind):
    return [Path(folder)/'connection'/(kind+suffix) for suffix in ('.old.jsonl','.jsonl')]

def records(folder,kind):
    for path in journal_files(folder,kind):
        try:
            if path.is_symlink():continue
            with path.open(encoding='utf-8',errors='replace') as f:
                for line in f:
                    try:
                        item=json.loads(line)
                        if isinstance(item,dict) and type(item.get('ts')) is int:yield item
                    except (ValueError,RecursionError):pass
        except OSError:pass

class Journal:
    """Separate lock from the approval queue. A failed log write never prevents a poll."""
    def __init__(self,folder,host):
        self.folder=folder
        self.host=host
        self.mutex=threading.RLock()
        self.closed=threading.Event()
        self.last=0
        self.last_at=0
        self.gap=False
        self.sample=0
        self.next_test=0
        self.bound=None
        self.reports=collections.deque(maxlen=192)
        self.last_tick=now()
        self.last_mono=time.monotonic()
        self.skipped=0
        self.announced=False
        self.throttle={}
        self.note('start')
    def launch(self):
        threading.Thread(target=self.watch,daemon=True,name='Deck connection monitor').start()
    def stop(self):
        with self.mutex:
            if not self.closed.is_set():
                self.closed.set()
                self.note('stop')
    def note(self,event,*,kind='events',**fields):
        # Only internal constant event names and validated scalars may reach this writer.
        with self.mutex:
            try:
                old,path=journal_files(self.folder,kind)
                path.parent.mkdir(mode=0o700,exist_ok=True)
                if path.parent.is_symlink() or path.is_symlink():raise OSError()
                if os.name!='nt':
                    info=path.parent.stat()
                    if info.st_uid!=os.getuid() or info.st_mode & 0o077:raise OSError()
                data={'ts':now(),'event':event,**fields}
                if self.skipped:data['lost']=self.skipped
                line=(json.dumps(data,separators=(',',':'),ensure_ascii=True)+'\n').encode('ascii')
                if len(line)>1024:raise ValueError()
                if path.exists() and path.stat().st_size+len(line)>LIMITS[kind]:os.replace(path,old)
                flags=os.O_WRONLY|os.O_CREAT|os.O_APPEND|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0)
                fd=os.open(path,flags,0o600)
                try:
                    meta=os.fstat(fd)
                    if not stat.S_ISREG(meta.st_mode) or (os.name!='nt' and (meta.st_uid!=os.getuid() or meta.st_mode & 0o077)):raise OSError()
                    if os.write(fd,line)!=len(line):raise OSError()
                finally:os.close(fd)
                self.skipped=0
                return True
            except (OSError,ValueError,TypeError,OverflowError):
                self.skipped+=1
                if not self.announced:
                    self.announced=True
                    print('连接日志暂时无法写入，服务继续运行。',file=sys.stderr,flush=True)
                return False
    def brief(self,event):
        # A TLS enrollment intentionally ends before HTTP. Do not treat this as a paired disconnect.
        with self.mutex:
            t=time.monotonic()
            if t-self.throttle.get(event,-100)>=5:
                self.throttle[event]=t
                self.note(event)
    def watch(self):
        while not self.closed.wait(2):
            self.tick()
    def tick(self):
        with self.mutex:
            if self.closed.is_set():return
            ts=now()
            mono=time.monotonic()
            wall=ts-self.last_tick
            elapsed=round(1000*(mono-self.last_mono))
            if elapsed>8000 or abs(wall-elapsed)>8000:
                self.note('monitor_pause',wall_ms=wall,elapsed_ms=elapsed)
            self.last_tick=ts
            self.last_mono=mono
            if self.last and mono-self.last>=GAP/1000:
                if not self.gap:
                    self.note('gap',last=self.last_at,ms=round((mono-self.last)*1000))
                    self.gap=True
                    self.next_test=0
                if mono>=self.next_test:
                    self.next_test=mono+30
                    # Check whether the selected address still belongs to this computer. No packet is sent.
                    try:
                        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                            sock.bind((self.host,0))
                        bound=True
                    except OSError:bound=False
                    if bound!=self.bound:
                        self.note('address_present' if bound else 'address_unavailable')
                        self.bound=bound
            if ts-self.sample>=60000 or ts<self.sample:
                self.sample=ts
                self.note('alive',last=self.last_at)
    def received(self,body,version):
        """Called only after LAN authentication, for /state only. Unknown clients still work."""
        rid=body.get('rid')
        if type(rid)!=str or not PROBE.fullmatch(rid):rid=''
        sent=body.get('pms')
        if type(sent)!=int or not 0<sent<10**13:sent=0
        with self.mutex:
            ts=now()
            mono=time.monotonic()
            gap_ms=round((mono-self.last)*1000) if self.last else 0
            if not self.last:self.note('first',rid=rid,version=version)
            elif self.gap or gap_ms>=GAP:
                if not self.gap:self.note('gap',last=self.last_at,ms=gap_ms)
                self.note('resumed',rid=rid,ms=gap_ms,last=self.last_at)
            self.gap=False
            self.bound=None
            self.last=mono
            self.last_at=ts
            self.note('request',kind='polls',rid=rid,phone_ms=sent,version=version)
            batch=body.get('diag')
            if not rid or type(batch)!=list or not 1<=len(batch)<=3:return rid,False
            valid=[clean_report(x) for x in batch]
            if not all(valid):return rid,False
            for item in valid:
                if item in self.reports:continue
                if not self.note('phone',rid=rid,phone_ms=sent,detail=item):return rid,False
                self.reports.append(item)
            return rid,True
    def sent(self,rid,status,began,ok):
        ms=max(0,round((time.monotonic()-began)*1000))
        event='reply' if ok else 'write_failed'
        self.note(event,kind='polls',rid=rid,http=status,ms=ms)
        if not ok or status!=200 or ms>=2000:
            self.note('write_failed' if not ok else 'server_error' if status!=200 else 'slow',rid=rid,http=status,ms=ms)

READ_FAULTS={'busy':'数据库正在被占用','access':'文件不可用或无读取权限','schema':'表或字段不兼容',
             'invalid':'数据库格式异常','io':'本机文件读取失败','other':'本机数据库读取失败'}
LABELS={'start':'服务启动','stop':'服务停止','first':'收到手机首次刷新',
        'gap':'超过 9 秒未收到手机刷新','resumed':'再次收到手机刷新','monitor_pause':'电脑采样暂停或系统时钟变化',
        'address_present':'原监听地址仍可用','address_unavailable':'无法绑定原局域网地址',
        'slow':'电脑响应较慢','server_error':'电脑返回错误','write_failed':'电脑写回响应失败',
        'tls_incomplete':'安全连接未完成，核对配对指纹时也会出现','auth_failed':'手机身份验证未通过',
        'http_incomplete':'未收到完整 HTTP 请求','handler_error':'电脑处理请求时发生异常',
        'alive':'电脑服务采样'}
for source,title in (('index','会话列表'),('history','轮次记录'),('completed','完成历史')):
    for fault,reason in READ_FAULTS.items():
        LABELS[source+'_'+fault]=title+' · '+reason
def when(ts):
    return time.strftime('%m-%d %H:%M:%S',time.localtime(ts/1000)) if ts else '—'
def describe(row,trace):
    ev=row['event']
    label=LABELS.get(ev,'其他事件')
    stamp=when(row['ts'])
    parts=[]
    rid=row.get('rid','')
    if ev=='phone':
        x=clean_report(row.get('detail'))
        if not x:return None
        # Keep the phone's original time. The outer record has the computer's receive time.
        label=PHONE_EVENTS[x['e']]
        parts.append(TRANSPORT[x['n']])
        if 's' in x:parts.append(PHASE[x['s']])
        if 'c' in x:parts.append(CAUSE[x['c']])
        if 'h' in x:parts.append('HTTP '+str(x['h']))
        if 'd' in x:parts.append(str(x['d'])+' ms')
        if 'a' in x:parts.append('累计失败 '+str(x['a'])+' 次')
        rid=x.get('r','')
        if x['e']=='failed' and rid:
            match=trace.get(rid)
            if match and match['event']=='reply':parts.append('电脑已写回 HTTP '+str(match['http']))
            elif match and match['event']=='write_failed':parts.append('电脑回包失败')
            elif match:parts.append('电脑已收到，未见写回')
            else:parts.append('现存电脑记录无匹配请求')
        stamp=when(x['t'])
        prefix='手机'
    else:
        prefix='电脑'
        if row.get('last'):parts.append('上次刷新 '+when(row['last']))
        if 'ms' in row:parts.append(str(row['ms'])+' ms')
        if 'wall_ms' in row:parts.append('系统时间相隔 '+str(row['wall_ms'])+' ms')
        if 'http' in row:parts.append('HTTP '+str(row['http']))
    if rid:parts.append('#'+rid)
    return stamp+'  '+prefix+'  '+label+('  ·  '+'  ·  '.join(parts) if parts else '')

def mac_evidence(start,end):
    """Read only lock transitions and *this listener's* connection timeouts on explicit local inspection."""
    if sys.platform!='darwin':return []
    import subprocess
    def at(ms):return time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(ms/1000))
    predicate=('(process == "loginwindow" AND (eventMessage CONTAINS[c] "screen locked" OR '
               'eventMessage CONTAINS[c] "screen unlocked")) OR (process == "kernel" AND '
               'eventMessage CONTAINS ":18765<->" AND eventMessage CONTAINS "tcp_connection_summary (tcp_drop")')
    result=[]
    try:
        args=['/usr/bin/log','show','--style','ndjson','--start',at(start-600000),
              '--end',at(min(now(),end+90000,start+900000)),'--predicate',predicate]
        raw=subprocess.run(args,capture_output=True,timeout=6,check=True).stdout
        for line in raw.splitlines():
            try:
                entry=json.loads(line)
                message=entry.get('eventMessage','').lower()
                stamp=entry.get('timestamp','')[:19]
                if not re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d',stamp):continue
                if 'screen locked' in message:label='Mac 锁屏'
                elif 'screen unlocked' in message:label='Mac 解锁'
                elif ('tcp_drop' in message and 'so_error: 60 ' in message and 'conn_time: 0.000' in message
                      and stamp>=at(start)):label='Deck 端口有连接建立超时'
                else:continue
                result.append(stamp[5:]+'  '+label)
            except (TypeError,ValueError,AttributeError):continue
    except (OSError,ValueError,OverflowError,subprocess.SubprocessError):pass
    return result[:12]

def last_gap(events):
    gap=resumed=None
    for row in events:
        if row['event']=='gap':
            gap=row.get('last')
            resumed=None
        elif gap and row['event'] in ('resumed','first'):
            if resumed is None:resumed=row['ts']
    return gap,resumed

def insight(events,start,end):
    """Show observations, not a claim that one device must be at fault."""
    clues=[]
    server={'address_unavailable':'电脑原局域网地址不可用','monitor_pause':'电脑采样出现停顿或时钟跳变',
            'server_error':'电脑返回错误','write_failed':'电脑回包失败','start':'电脑服务启动','stop':'电脑服务退出'}
    for row in events:
        if row['event']=='phone':
            x=clean_report(row.get('detail'))
            if not x or not row.get('phone_ms'):continue
            estimated=x['t']+row['ts']-row['phone_ms']
            if not start-2500<=estimated<=end+2500:continue
            if x['e'] in ('screen_off','screen_on','pause','resume','start','network','stalled'):
                clues.append('手机'+PHONE_EVENTS[x['e']] if not x['e'].startswith('screen') else PHONE_EVENTS[x['e']])
            if x['n']=='none':clues.append('手机无默认网络')
            if x['e']=='failed':
                clues.append('手机'+PHASE.get(x.get('s'),'刷新')+'时出现'+CAUSE.get(x.get('c'),'错误'))
        elif row['event'] in server and start<=row['ts']<=end:clues.append(server[row['event']])
    return list(dict.fromkeys(clues))[:8]

def report(folder=None,include_system=False):
    if folder is None:folder=storage()
    events=[]
    alive=None
    lost=0
    for row in records(folder,'events'):
        if type(row.get('lost')) is int:lost+=row['lost']
        if row.get('event')=='alive':alive=row
        elif row.get('event')=='phone' or row.get('event') in LABELS:events.append(row)
    polls={};last=None
    trace_gap=None
    offsets=collections.deque(maxlen=25)
    for row in records(folder,'polls'):
        if row.get('event') not in ('request','reply','write_failed'):continue
        if type(row.get('lost')) is int:lost+=row['lost']
        if row.get('rid'):polls[row['rid']]=row
        if row.get('event')=='request':
            # A service restart or computer sleep can interrupt the monitor itself.
            if last and row['ts']-last['ts']>=GAP:trace_gap=(last['ts'],row['ts'])
            last=row
            if type(row.get('phone_ms')) is int and row['phone_ms']>0:
                offsets.append(row['ts']-row['phone_ms'])
    print('Agent Deck  ·  连接日志')
    if last:print('电脑最后收到手机刷新  '+when(last['ts']))
    if alive:print('电脑服务最后采样      '+when(alive['ts']))
    if lost:print('存储曾不可用，记录缺失 %d 条。'%lost)
    if offsets:
        delta=sorted(offsets)[len(offsets)//2]/1000
        if abs(delta)>=1:
            print('手机时间约比电脑%s %.1f 秒，估算包含传输延迟。核对时优先使用 # 编号。'%('慢' if delta>0 else '快',abs(delta)))
    if not events:print('本机还没有连接记录。请先启动新版电脑端。')
    else:
        start,end=last_gap(events)
        if trace_gap and (not start or trace_gap[0]>start):
            start,end=trace_gap
        if start:
            print('\n最近一次刷新中断  '+when(start)+' → '+(when(end)+'，相隔 %.1f 秒'%((end-start)/1000) if end else '尚未收到新的刷新'))
            clues=insight(events,start,end or now())
            if clues:print('同期记录  '+' · '.join(clues))
            if include_system:
                for line in mac_evidence(start,end or now()):print(line)
        print('\n按电脑记录顺序显示，手机事件保留原时间。# 编号可核对同一次刷新。')
        for row in events[-60:]:
            try:
                line=describe(row,polls)
                if line:print(line)
            except (ValueError,TypeError,KeyError,OverflowError,OSError):continue
        print('\n未找到对应请求可能是通信中断、服务未运行或记录已轮换。仅凭此项无法判断具体设备。')
    print('日志目录  '+str(Path(folder)/'connection'))
if __name__=='__main__':report(include_system='--mac' in sys.argv)
