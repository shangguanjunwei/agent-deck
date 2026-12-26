"""Copy only the optional question skill. Never edit Codex configuration or hooks."""
from pathlib import Path
import os,shutil,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_link import BASE,storage

def install():
    source=BASE/'codex-deck-ask'
    home=Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).expanduser()
    target=home/'skills'/source.name
    # The destination contains only the skill and a pointer to this machine's own data directory.
    if target.exists() or target.is_symlink():
        print('这个名称的技能已存在，保留原文件。',target)
        return
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(source,target,ignore=shutil.ignore_patterns('*.pyc','__pycache__','service-dir'))
    (target/'scripts/service-dir').write_text(str(storage())+'\n',encoding='utf-8')
    print('已安装双端提问技能。新会话中可说「用 $codex-deck-ask 把需要我选择的问题同时发到手机和电脑」。')
    print('如需停用，可从 Codex 的技能列表停用，或移走以下目录。')
    print(target)

if __name__=='__main__':install()
