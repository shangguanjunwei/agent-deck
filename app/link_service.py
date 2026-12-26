"""Run a single Deck service until the final Codex host exits. No login registration."""
from pathlib import Path
import contextlib
import os
import re
import signal
import socket
import socketserver
import sqlite3
import sys
import threading
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import link_state as state
import deck

def address(cfg):
    available=deck.machine.addresses()
    wanted=cfg.get('address')
    if wanted in available:return wanted
    if len(available)==1:return available[0]
    return None


def check_account():
    if not deck.DB.is_file():return False
    try:
        deck.choose_account()
        return bool(deck.rows())
    except (sqlite3.Error,OSError,SystemExit):return False


def close_server(server):
    if server:
        with contextlib.suppress(OSError):
            server.shutdown()
            server.server_close()


def main():
    os.umask(0o077)
    stop=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:stop.set())
    with state.locked():
        cfg=state.settings();d=state.session()
        if not cfg or d.get('worker',{}).get('pid')!=os.getpid():return
        run=d['run']
    keys=state.ROOT
    server=local=legacy=None
    ready=False
    next_attempt=0
    next_net=0
    host=None
    status='starting'
    old_pair=None
    stamp=0
    try:
        while not stop.is_set():
            with state.locked():
                d=state.session()
                if d.get('run')!=run:return
                active=state.owners(d)
                if not active or d.get('stopping') or not state.linked():
                    d['stopping']=True;state.write(state.RUN,d)
                    break
                previous=dict(d)
                d['owners']=active
                pair=d.get('pair')
                with deck.lock:
                    if pair and (pair['owner'] not in active or time.time()>=pair['until']):
                        d.pop('pair',None);pair=None
                    if pair!=old_pair:
                        old_pair=pair
                        deck.tries=0;deck.paircode=''
                        deck.pair_hash=pair['digest'] if pair else ''
                        deck.until=pair['until'] if pair else 0
                    if pair and deck.phone and not deck.pair_hash:
                        d.pop('pair',None);old_pair=None;d['paired_at']=int(time.time())
                newstamp=int(deck.lastphone) if deck.phone_online() else 0
                if newstamp!=stamp:
                    deck.machine.write_private(keys/'status',str(newstamp));stamp=newstamp
                d.update(status=status,last=stamp,address=host)
                if previous!=d:state.write(state.RUN,d)
            now=time.monotonic()
            if not ready and now>=next_attempt:
                next_attempt=now+4
                if not check_account():
                    status='database';stop.wait(.65);continue
                try:
                    deck.machine.setup_tls()
                    if (keys/'paired').is_file():
                        digest=(keys/'paired').read_text(encoding='ascii').strip()
                        if not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Pairing data')
                        deck.phone=digest
                    deck.device=deck.machine.host_name()
                    if cfg['relay']:
                        if not deck.PORTABLE and hasattr(socketserver,'ThreadingUnixStreamServer'):
                            if deck.SOCK.is_socket():deck.SOCK.unlink()
                            legacy=socketserver.ThreadingUnixStreamServer(str(deck.SOCK),deck.Hook)
                            legacy.daemon_threads=True
                            threading.Thread(target=legacy.serve_forever,daemon=True).start()
                        deck.relay=True
                        local=deck.local_start()
                        threading.Thread(target=deck.hookcheck,daemon=True).start()
                    threading.Thread(target=deck.system,daemon=True).start()
                    ready=True
                except (Exception,SystemExit):
                    if local or legacy:break
                    status='setup';stop.wait(.65);continue
            if ready and not server and now>=next_net:
                next_net=now+6
                host=address(cfg)
                if not host:status='network'
                else:
                    try:
                        server=deck.start(host,18765,True)
                        status='ready'
                    except OSError:status='busy'
            elif server and now>=next_net:
                # No scanning while connected. Only test that our selected
                # local address can still be bound after a network change.
                next_net=now+12
                try:
                    with socket.socket() as s:s.bind((host,0))
                except OSError:
                    close_server(server);server=None;host=None
                    status='network';next_net=now
            stop.wait(.65)
    finally:
        with state.locked():
            d=state.session()
            if d.get('run')==run:
                d['stopping']=True;state.write(state.RUN,d)
        # Release the LAN port first. No pending request is ever granted on exit.
        close_server(server)
        if deck.relay:deck.terminals.close()
        close_server(local);close_server(legacy)
        with state.locked():
            if state.session().get('run')==run:
                if legacy:deck.SOCK.unlink(missing_ok=True)
                if local:(keys/'relay.json').unlink(missing_ok=True)
                (keys/'status').unlink(missing_ok=True)
                state.RUN.unlink(missing_ok=True)

if __name__=='__main__':main()
