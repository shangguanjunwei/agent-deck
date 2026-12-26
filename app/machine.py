"""Small platform-specific parts for a LAN-only companion."""
import ctypes, hashlib, ipaddress, os, platform, re, secrets, shutil, socket, ssl, subprocess, sys
from pathlib import Path
from local_link import storage

KEYS=storage()
OS={'Darwin':'macOS','Windows':'Windows','Linux':'Linux'}.get(platform.system(),'电脑')
def clean_name(s):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]',' ',s).split())

def host_name():
    name=(KEYS/'name').read_text(encoding='utf-8') if (KEYS/'name').is_file() else socket.gethostname().split('.')[0]
    return clean_name(name)[:40] or OS

def write_private(path,data):
    tmp=path.with_name(path.name+'.'+secrets.token_hex(5)+'.tmp')
    with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='utf-8') as f:
        f.write(data)
    os.replace(tmp,path)

def private(ip):
    try:
        value=ipaddress.IPv4Address(ip)
        return any(value in ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
    except (ValueError,TypeError):return False

def addresses():
    found=[]
    def add(addr):
        if private(addr) and addr not in found:found.append(addr)
    cmds=[]
    if sys.platform=='darwin':cmds=[['/usr/sbin/ipconfig','getifaddr','en'+str(i)] for i in range(12)]
    if sys.platform.startswith('linux'):cmds=[['hostname','-I']]
    for cmd in cmds:
        try:
            stdout=subprocess.run(cmd,capture_output=True,timeout=3).stdout.decode('ascii','ignore')
            for ip in stdout.split():add(ip)
        except (OSError,subprocess.TimeoutExpired):pass
    try:
        for x in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET,socket.SOCK_STREAM):
            add(x[4][0])
    except OSError:pass
    return found

def choose_address():
    given=os.environ.get('CODEX_DECK_IP','')
    if given:
        if not private(given):raise SystemExit('只支持家庭局域网 IPv4 地址。')
        return given
    options=addresses()
    if not options:raise SystemExit('未检测到家庭局域网，请检查 Wi-Fi 或指定 CODEX_DECK_IP。')
    if len(options)>1 and sys.stdin.isatty():
        for i,x in enumerate(options,1):print('  %d   %s'%(i,x))
        answer=input('选择与手机同一网络的编号，直接回车使用第一个  ').strip() or '1'
        if not answer.isdecimal() or not 1<=int(answer)<=len(options):raise SystemExit('地址编号无效')
        return options[int(answer)-1]
    return options[0]

def cert_id():
    der=ssl.PEM_cert_to_DER_cert((KEYS/'cert.pem').read_text(encoding='ascii'))
    return hashlib.sha256(der).hexdigest()

def fingerprint():
    fp=cert_id().upper()
    return ' '.join(fp[i:i+8] for i in range(0,len(fp),8))

def setup_tls():
    key,cert=KEYS/'key.pem',KEYS/'cert.pem'
    if key.is_file() and cert.is_file():return
    if key.exists() or cert.exists():raise SystemExit('本机密钥文件不齐全，请恢复原文件或重新建立配对目录。')
    openssl=shutil.which('openssl')
    if not openssl and os.name=='nt':
        for base in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
            root=Path(os.environ.get(base,'C:\\'))/'Git'
            for location in ('usr/bin','mingw64/bin'):
                exe=root/location/'openssl.exe'
                if exe.is_file():openssl=str(exe);break
    if openssl:
        subprocess.run([openssl,'req','-newkey','rsa:3072','-x509','-sha256','-nodes','-days','1825',
            '-subj','/CN=Agent Deck Local','-keyout',str(key),'-out',str(cert)],
            stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True,timeout=90)
    elif os.name=='nt':
        # PowerShell 5.1 / .NET Framework 4.7.2 or later. No certificate-store changes.
        script=r"""
$ErrorActionPreference='Stop'
$rsa=[System.Security.Cryptography.RSACng]::new(3072)
try {
  $req=[System.Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=Agent Deck Local',$rsa,[System.Security.Cryptography.HashAlgorithmName]::SHA256,[System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
  $c=$req.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-5),[DateTimeOffset]::UtcNow.AddYears(5))
  $key=[Convert]::ToBase64String($rsa.Key.Export([System.Security.Cryptography.CngKeyBlobFormat]::Pkcs8PrivateBlob),[Base64FormattingOptions]::InsertLineBreaks)
  $cert=[Convert]::ToBase64String($c.RawData,[Base64FormattingOptions]::InsertLineBreaks)
  [IO.File]::WriteAllText((Join-Path $pwd 'key.pem'),"-----BEGIN PRIVATE KEY-----\n$key\n-----END PRIVATE KEY-----\n",[Text.Encoding]::ASCII)
  [IO.File]::WriteAllText((Join-Path $pwd 'cert.pem'),"-----BEGIN CERTIFICATE-----\n$cert\n-----END CERTIFICATE-----\n",[Text.Encoding]::ASCII)
} finally { $rsa.Dispose() }
"""
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script.replace('\\n',chr(96)+'n')],cwd=KEYS,check=True,timeout=60)
    else:raise SystemExit('首次启动需要系统提供 openssl。')
    if os.name!='nt':key.chmod(0o600)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert,key)

def other_usage():
    if sys.platform.startswith('linux'):
        with open('/proc/stat',encoding='ascii') as f:
            times=list(map(int,f.readline().split()[1:9]))
        with open('/proc/meminfo',encoding='ascii') as f:
            memory={s.split(':',1)[0]:int(s.split()[1])*1024 for s in f if ':' in s}
        return sum(times),sum(times[3:5]),memory['MemTotal'],memory.get('MemAvailable',memory['MemFree'])
    if os.name=='nt':
        class Memory(ctypes.Structure):
            _fields_=[('size',ctypes.c_uint32),('percent',ctypes.c_uint32)]+[(n,ctypes.c_uint64) for n in
                 ('total','available','page','freepage','virtual','freevirtual','extended')]
        d=Memory();d.size=ctypes.sizeof(d)
        idle,kernel,user=(ctypes.c_uint64() for _ in range(3))
        lib=ctypes.windll.kernel32
        if not lib.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kernel),ctypes.byref(user)) or not lib.GlobalMemoryStatusEx(ctypes.byref(d)):
            raise OSError('metrics')
        return kernel.value+user.value,idle.value,d.total,d.available
    raise OSError('metrics')
