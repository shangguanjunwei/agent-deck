#!/usr/bin/env python3
"""Build the Android client offline with JDK 17 and Android SDK Build Tools."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / 'android'
MANIFEST = ANDROID / 'AndroidManifest.xml'
NAME = ET.parse(MANIFEST).getroot().attrib['{http://schemas.android.com/apk/res/android}versionName']
EXE = '.exe' if os.name == 'nt' else ''


def run(*cmd, cwd):
    subprocess.run([os.fspath(c) for c in cmd], check=True, cwd=cwd)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--sdk', default=os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT'))
    p.add_argument('--tools', type=Path, help='Build Tools directory (default 34.0.0)')
    p.add_argument('--platform', type=Path, help='android.jar (default API 34)')
    p.add_argument('--keystore', type=Path)
    p.add_argument('--password-file', type=Path, help='external file containing the keystore password')
    p.add_argument('--alias', help='signing alias, if the keystore has several keys')
    p.add_argument('--test-json', type=Path, help='optional JVM org.json JAR to run headless native tests')
    p.add_argument('--out', type=Path, default=ROOT / 'dist')
    args = p.parse_args()
    if not args.sdk and not (args.platform and args.tools):
        p.error('Set ANDROID_HOME or pass --tools and --platform.')
    if bool(args.keystore) != bool(args.password_file):
        p.error('Supply both --keystore and --password-file, or neither.')
    sdk = Path(args.sdk or '.').expanduser()
    tools = (args.tools or sdk/'build-tools/34.0.0').resolve()
    platform = (args.platform or sdk/'platforms/android-34/android.jar').resolve()
    binaries = Path(os.environ['JAVA_HOME']) / 'bin' if os.getenv('JAVA_HOME') else None
    def java_bin(name):
        if binaries:
            return (binaries / (name + EXE)).resolve()
        path = shutil.which(name)
        if not path:
            raise SystemExit('JDK 17 required. Set JAVA_HOME.')
        return Path(path)
    java, javac = java_bin('java'), java_bin('javac')
    aapt = tools/('aapt2'+EXE)
    signer = tools/'lib/apksigner.jar'
    dex = tools/'lib/d8.jar'
    for f in (aapt, platform, signer, dex, java, javac):
        if not f.is_file():
            p.error('Missing SDK or JDK component: ' + str(f))
    for f in (args.keystore, args.password_file):
        if f and (not f.is_file() or ROOT in f.resolve().parents):
            p.error('Use an existing key and password file stored outside the repository.')
    dest = args.out.resolve()
    dest.mkdir(parents=True,exist_ok=True)
    filename = 'AgentDeck-' + NAME + ('.apk' if args.keystore else '-unsigned.apk')
    with tempfile.TemporaryDirectory(prefix='agent-deck-build-') as tmp:
        tmp = Path(tmp)
        assets, classes = tmp/'assets', tmp/'classes'
        assets.mkdir()
        classes.mkdir()
        for name in ('index.html', 'deck.js', 'deck.css'):
            shutil.copyfile(ROOT/'app/ui'/name, assets/name)
        shutil.copyfile(ROOT/'LICENSE', assets/'LICENSE')
        run(aapt, 'compile', '--dir', ANDROID/'res', '-o', 'res.zip', cwd=tmp)
        run(aapt, 'link', '-I', platform, '-A', assets, '--manifest', MANIFEST,
            '-o', 'unsigned.apk', 'res.zip', cwd=tmp)
        sources = sorted(ANDROID.glob('*.java'))
        run(javac, '--release', '8', '-encoding', 'UTF-8', '-cp', platform, '-d', classes, *sources, cwd=tmp)
        if args.test_json:
            test_out = tmp/'test-classes'
            test_out.mkdir()
            cp = os.pathsep.join(map(str,[test_out, classes, args.test_json.resolve(), platform]))
            tests = sorted((ANDROID/'tests').glob('*.java'))
            run(javac,'--release','8','-encoding','UTF-8','-cp',cp,'-d',test_out,*tests,cwd=tmp)
            for test in tests:
                run(java,'-ea','-cp',cp,'local.codex.deck.'+test.stem,cwd=tmp)
        run(java,'-cp',dex,'com.android.tools.r8.D8','--min-api','26','--lib',platform,
            '--output',tmp,*sorted(classes.rglob('*.class')),cwd=tmp)
        with zipfile.ZipFile(tmp/'unsigned.apk','a',compression=zipfile.ZIP_DEFLATED) as z:
            z.write(tmp/'classes.dex','classes.dex')
        result = tmp/'unsigned.apk'
        if args.keystore:
            options = ['--ks',args.keystore.resolve(),'--ks-pass','file:'+str(args.password_file.resolve())]
            if args.alias:
                options += ['--ks-key-alias',args.alias]
            run(java,'-jar',signer,'sign',*options,'--v4-signing-enabled','false',
                '--out','signed.apk','unsigned.apk',cwd=tmp)
            result = tmp/'signed.apk'
            run(java,'-jar',signer,'verify','--verbose','--print-certs',result,cwd=tmp)
        with zipfile.ZipFile(result) as z:
            wanted = {'assets/'+f.name:f.read_bytes() for f in assets.iterdir()}
            if (z.testzip() or set(n for n in z.namelist() if n.startswith('assets/')) != set(wanted)
                    or any(z.read(k)!=v for k,v in wanted.items()) or z.read('classes.dex')!=(tmp/'classes.dex').read_bytes()):
                raise SystemExit('Invalid APK payload')
        shutil.copyfile(result, dest/filename)
        print(hashlib.sha256(result.read_bytes()).hexdigest(), filename)


if __name__ == '__main__':
    main()
