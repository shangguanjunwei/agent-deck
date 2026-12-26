"""Identify a *live* Codex host, never an arbitrary process carrying 'codex' in its path.

We inspect executable names, process ancestry and creation times only. Never
read command-line prompts or environment secrets. No polling when Deck is off.
"""
import ctypes as C
import os
from pathlib import Path, PureWindowsPath
import plistlib
import sys

if sys.platform=='darwin':
    lib=C.CDLL('/usr/lib/libproc.dylib')
    # proc_bsdinfo from the macOS SDK, PROC_PIDTBSDINFO.
    class BSD(C.Structure):
        _fields_=[('flags',C.c_uint32),('status',C.c_uint32),('exit',C.c_uint32),
                  ('pid',C.c_uint32),('ppid',C.c_uint32),('uid',C.c_uint32),
                  ('other',C.c_uint32*6),('names',C.c_char*48),('counts',C.c_uint32*6),
                  ('sec',C.c_uint64),('usec',C.c_uint64)]
    def bsd(pid):
        b=BSD()
        if (lib.proc_pidinfo(pid,3,0,C.byref(b),C.sizeof(b))!=C.sizeof(b)
                or b.pid!=pid or b.uid!=os.getuid() or b.status==5):return None
        return b
    def born(pid):
        b=bsd(pid)
        return b.sec*1000000+b.usec if b else None
    def path(pid):
        buf=C.create_string_buffer(4096)
        return os.fsdecode(buf.value) if lib.proc_pidpath(pid,buf,len(buf))>0 else ''
    def processes():
        n=max(4096,lib.proc_listallpids(None,0)+256)
        arr=(C.c_int*n)()
        size=lib.proc_listallpids(arr,C.sizeof(arr))
        for pid in arr[:max(0,size)]:
            b=bsd(pid)
            if b:yield pid,b.ppid
elif os.name=='nt':
    from ctypes import wintypes as W
    kernel=C.WinDLL('kernel32',use_last_error=True)
    class Entry(C.Structure):
        _fields_=[('size',W.DWORD),('usage',W.DWORD),('pid',W.DWORD),('heap',C.c_size_t),
                  ('module',W.DWORD),('threads',W.DWORD),('ppid',W.DWORD),
                  ('pri',W.LONG),('flags',W.DWORD),('name',W.WCHAR*260)]
    kernel.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];kernel.OpenProcess.restype=W.HANDLE
    kernel.CloseHandle.argtypes=[W.HANDLE]
    kernel.GetProcessTimes.argtypes=[W.HANDLE]+[C.POINTER(W.FILETIME)]*4
    kernel.GetExitCodeProcess.argtypes=[W.HANDLE,C.POINTER(W.DWORD)]
    kernel.CreateToolhelp32Snapshot.argtypes=[W.DWORD,W.DWORD]
    kernel.CreateToolhelp32Snapshot.restype=W.HANDLE
    kernel.Process32FirstW.argtypes=kernel.Process32NextW.argtypes=[W.HANDLE,C.POINTER(Entry)]
    kernel.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)]
    def session(pid):
        out=W.DWORD()
        return out.value if kernel.ProcessIdToSessionId(pid,C.byref(out)) else None
    current_session=session(os.getpid())
    def born(pid):
        if session(pid)!=current_session:return None
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return None
        try:
            start,end,cpu,user=(W.FILETIME() for _ in range(4))
            if not kernel.GetProcessTimes(handle,C.byref(start),C.byref(end),C.byref(cpu),C.byref(user)):return None
            status=W.DWORD()
            if not kernel.GetExitCodeProcess(handle,C.byref(status)) or status.value!=259:return None
            return (start.dwHighDateTime<<32)+start.dwLowDateTime
        finally:kernel.CloseHandle(handle)
    def path(pid):
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return ''
        try:
            buf=C.create_unicode_buffer(32768);n=W.DWORD(len(buf))
            return buf.value if kernel.QueryFullProcessImageNameW(handle,0,buf,C.byref(n)) else ''
        finally:kernel.CloseHandle(handle)
    def processes():
        snap=kernel.CreateToolhelp32Snapshot(2,0)
        if not snap or snap==W.HANDLE(-1).value:return
        try:
            e=Entry();e.size=C.sizeof(e)
            ok=kernel.Process32FirstW(snap,C.byref(e))
            while ok:
                if session(e.pid)==current_session:yield e.pid,e.ppid
                ok=kernel.Process32NextW(snap,C.byref(e))
        finally:kernel.CloseHandle(snap)
else:
    def stat(pid):
        try:
            f=Path('/proc')/str(pid)/'stat'
            if f.stat().st_uid!=os.getuid():return None
            fields=f.read_bytes().rsplit(b') ',1)[1].split()
            if fields[0] in (b'Z',b'X'):return None
            return int(fields[1]),int(fields[19])
        except (OSError,ValueError,IndexError):return None
    def born(pid):
        row=stat(pid)
        return row[1] if row else None
    def path(pid):
        try:return os.readlink('/proc/'+str(pid)+'/exe')
        except OSError:return ''
    def processes():
        for name in os.listdir('/proc'):
            if name.isdigit():
                pid=int(name);row=stat(pid)
                if row:yield pid,row[0]


def reference(pid,kind):
    stamp=born(pid)
    if not stamp:return None
    return dict(pid=pid,created=stamp,kind=kind)


def alive(ref):
    if not isinstance(ref,dict):return False
    pid=ref.get('pid')
    if type(pid)!=int or not 1<pid<2**31 or not ref.get('created'):return False
    return ref['created']==born(pid)


def windows_desktop(exe):
    p=PureWindowsPath(exe)
    if p.name.lower() not in ('codex.exe','chatgpt.exe'):return False
    # The Windows app also ships a codex.exe CLI in its resources directory.
    # That child can restart independently of the actual desktop application.
    folders=[v.lower() for v in p.parent.parts]
    if 'resources' in folders:return False
    if any(v.startswith('openai.codex_') for v in folders):return True
    if folders[-2:]==['programs','codex']:return True
    return p.name.lower()=='codex.exe' and (Path(exe).parent/'resources/app.asar').is_file()


def is_desktop(exe):
    if not exe:return False
    p=Path(exe)
    if sys.platform=='darwin':
        if p.name not in ('Codex','ChatGPT') or p.parent.name!='MacOS':return False
        try:
            with (p.parent.parent/'Info.plist').open('rb') as f:meta=plistlib.load(f)
            return meta.get('CFBundleIdentifier')=='com.openai.codex' and meta.get('CFBundleExecutable')==p.name
        except (OSError,ValueError,plistlib.InvalidFileException):return False
    if os.name=='nt':return windows_desktop(exe)
    return p.name in ('Codex','codex-desktop') or (p.name=='codex' and (p.parent/'resources/app.asar').is_file())


def desktops():
    """Only called on explicit attach, launch and setup. Not a background scanner."""
    matching={}
    for pid,ppid in processes():
        if pid<=1:continue
        exe=path(pid)
        if is_desktop(exe):matching[pid]=ppid
    return [r for pid,ppid in matching.items() if ppid not in matching
            for r in (reference(pid,'desktop'),) if r]


def from_client():
    """The stdio lifetime bounds CLI and IDE sessions, including shared CLI daemons."""
    pid=os.getppid()
    tree=dict(processes())
    ancestor=False
    for _ in range(18):
        if not pid or pid<=1:break
        exe=path(pid)
        if is_desktop(exe):return reference(pid,'desktop')
        name=Path(exe).name.lower()
        if ancestor and (name in ('sh','bash','zsh','fish','cmd.exe','powershell.exe','pwsh.exe',
                                  'terminal','windowsterminal.exe') or name.startswith('python')):
            break
        if name in ('codex','codex.exe','codex-cli','codex-cli.exe'):
            ancestor=True
        parent=tree.get(pid)
        if parent==pid:break
        pid=parent
    return reference(os.getpid(),'session') if ancestor else None
