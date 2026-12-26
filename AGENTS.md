# 在本机安装 Agent Deck

本文件给受用户委托安装、升级或维护 Agent Deck 的 Codex 使用。仅收到仓库链接、询问功能或审阅代码时，先分清用户的目标。下面的安装流程适用于明确要求安装到当前电脑的情况。

## 用户要求安装时

1. 阅读 [README](README.md) 和 [安装手册](docs/INSTALL.md)。从用户指定的公开仓库获取完整项目，检查工作树和安装脚本。不要覆盖现有同名目录或用管理员权限运行。优先使用独立下载目录，安装程序会把运行文件复制到固定位置。
2. 用当前用户的稳定 Python 3.9+ 解释器。macOS / Linux 用 `python3 -IB -X utf8 install.py check`，Windows 优先 `py -3 -IB -X utf8 install.py check`，也可用 `python -IB -X utf8`。检查 `problems`、`target`、`registered`、`paired`、`running`、`choose_address` 和 `choose_account`。不用打印整个用户配置、会话内容或密钥。`codex_cli=false` 不影响已经有本地会话的桌面版。
3. 有问题先定位原因。已在其他路径安装时按原路径核对，保留已配对电脑、用户选定的模式和其他 MCP 配置。不要为了更新终止当前 Codex 会话。多网卡或多账户无法从上下文确定时，留给用户在本机终端选。不要猜第一个账号。
4. 新装默认运行 `python3 -IB -X utf8 install.py install --no-pair`，Windows 替换解释器前缀。仅监控时加 `--monitor-only`。只使用检查返回的本机地址作为 `--ip`。使用自定义目录时，对每条管理命令传入相同的 `--target`。
5. 若尚未配对，在用户能直接看到的独立本机终端打开安装目录下的 `Pair-macOS.command`、`Pair-Windows.cmd` 或 `Pair-Linux.sh`，具体命令见安装手册。不要在会采集输出的工具里直接运行 `pair`。提示用户打开手机「设置 → 管理电脑 → 添加电脑」，核对完整指纹并输入本机显示的一次性配对码。已经配对时跳过这一步。重新配对会替换本机原授权。
6. 运行 `install.py status`。若 Codex 早于联动启动，先在当前桌面打开已有本地会话，必要时提示用户在合适时机重启对应客户端。用实际状态区分已配置、已配对和手机在线。不要把安装成功描述成真机已联通。
7. 说明安装目录、哪些文件发生改变、实测结果和剩余手动步骤，以及如何通过 `install.py menu` 或 `install.py disable` 管理。不要在聊天中粘贴配对码、令牌、密钥或完整日志。

## 权限和运行范围

- 默认只登记当前用户的 `mcp_servers.codex_deck_link`，不添加系统自启项。默认不安装问答技能和审批钩子。用户需要时按手册说明启动菜单 3 或 4。由用户在本机核对并决定是否信任钩子。保留现有策略，不自动批准操作。
- 仅在可信局域网使用。不申请公网端口，不关防火墙，不引入云端中转，不读取浏览器凭据。无需手机 USB 调试、Mac 辅助功能、Root 或刷机。
- 不要提交或上传 `.codex-deck`、个人 Codex 配置、手机配对材料、签名私钥、日志、真实会话和屏幕截图。不要将其他电脑的配对目录复制到新机器。

## 维护时

在项目根目录运行 `python3 -IB -m unittest discover -s tests`。涉及安装程序时使用临时用户目录和模拟会话，避免改动真实配置。Android 构建与签名见 [Android 指南](docs/ANDROID.md)。更新版本时同步检查安装文件清单、下载地址和校验文件。
