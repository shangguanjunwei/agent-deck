# Agent Deck

让闲置的安卓手机成为 Codex 的桌面面板。把手机横放在手边，就能看见同一局域网里多台电脑上正在进行的会话、已用时间和资源占用。需要你作决定时，手机可以响铃、振动并显示相应请求。

**[下载 Android 客户端](https://github.com/shangguanjunwei/agent-deck/raw/refs/heads/main/downloads/AgentDeck-0.18.0.apk)** · **[下载电脑端 ZIP](https://github.com/shangguanjunwei/agent-deck/raw/refs/heads/main/downloads/AgentDeck-Setup-0.18.0.zip)** · [SHA-256 校验值](https://github.com/shangguanjunwei/agent-deck/blob/main/downloads/SHA256SUMS) · [安装与排障](docs/INSTALL.md) · [手机设置与构建](docs/ANDROID.md)

![一张运行中的会话卡片和两台电脑最近一分钟的 CPU、内存趋势](docs/images/trends.png)

> 截图使用演示数据。当前发布包含 Android 0.18.0 和电脑端 0.13.2。手机与电脑通过局域网直接通信。无需刷机、Root、USB 常连、Mac 辅助功能或公网转发。Codex 本身仍按原有方式访问模型服务。

横屏首页优先显示会话。空位可以查看各台在线电脑最近一分钟的 CPU 和内存变化，[会话占满一页时](docs/images/dashboard.png)自动收起趋势图。底部仍保留即时用量。想恢复简洁布局，可以关闭「设置 → 空位显示性能趋势」。

手机可与电脑端 0.13.1 和 0.13.2 同时使用。逐台[原路径升级](docs/INSTALL.md)到 0.13.2 后，默认首页会省去已结束的会话卡片，完成提醒仍单独同步。新版还会在电脑连接日志中区分会话列表和完成历史各自的读取问题。

## 在另一台电脑上，让 Codex 帮你安装

在那台电脑上打开一个**本地** Codex 会话，把下面这段话发给它即可。

```text
请把 https://github.com/shangguanjunwei/agent-deck 安装到这台电脑。按 README 和 AGENTS.md 先检查环境，保留已有配置和配对，设置为随 Codex 启停。需要配对时打开本机终端让我操作，完成后检查状态。先不改审批钩子或系统启动项。
```

如果你的手机已经装好了 Deck，只需要在新电脑上安装电脑端，然后在手机上**添加电脑**。原来连接的电脑可以保留。每台电脑独立配对，不能复制另一台电脑的密钥。

**需要在手机上审批命令？** 默认安装提供监控、完成提醒和问答通道。桌面审批需另行启用菜单 `4`，并由你在 Codex 确认信任。要让手机和电脑在同一时刻都能处理同一条请求，见下方「选择交互方式」。

## 准备工作

| 设备 | 要求 |
| --- | --- |
| 手机 | Android 8.0 或以上，系统 WebView 可用。推荐横屏放置，首次安装使用上面的 APK。 |
| 电脑 | macOS、Windows 或 Linux，使用和 Codex 相同的系统用户。Python 3.9+，建议 3.11 或以上。macOS / Linux 首次配对需要 OpenSSL，Windows 可用 OpenSSL 或系统 PowerShell 与 .NET。 |
| Codex | 已登录并至少打开过一个未归档的本地会话。可选双端终端模式还需兼容的 Codex CLI。 |
| 网络 | 手机和电脑在能互访的可信局域网。使用电脑的私有 IPv4 地址和 TCP `18765`，不要映射到公网。 |

### 也可以自己装

下载并完整解压电脑端 ZIP，或用下列命令获取源码。只需选一种方式。安装前进入含有 `install.py` 的目录。

```sh
git clone https://github.com/shangguanjunwei/agent-deck.git
cd agent-deck
```

在**本机交互式终端**先运行检查。若 `problems` 为空，再运行安装命令。安装程序会将运行文件复制到用户目录，第一次安装会显示配对信息。

**macOS / Linux**

```sh
python3 -IB -X utf8 install.py check
python3 -IB -X utf8 install.py install
```

**Windows PowerShell**

```powershell
py -3 -IB -X utf8 .\install.py check
py -3 -IB -X utf8 .\install.py install
```

Windows 没有 `py` 时，可将 `py -3` 替换成已安装的 Python 3 命令 `python`。如果有多个账户或网卡，根据提示选择正确的账户和与手机互通的局域网地址。安装只用到 Python 标准库和随附的两个 wheel，无需单独安装 Python 包。

### 首次配对

1. 保持电脑的配对终端打开。在手机「设置 → 管理电脑 → 添加电脑」中输入终端显示的电脑 IPv4 地址。
2. 点「核对电脑」，对照两端显示的 **8 组证书指纹**。若有任何一组不同，请停止配对。
3. 一致后输入本机终端里的 **8 位一次性配对码**，有效期 10 分钟。请勿把配对码发到聊天、截图或 GitHub。
4. 打开 Codex 的本地会话，查看手机联网状态。在电脑运行 `python3 -IB -X utf8 install.py status`，Windows 使用 `py -3` 前缀。只有显示「手机在线」才说明双方此刻连通。
5. 在别的电脑上重复上述步骤。需要方便区分设备时，打开电脑端菜单 `5` 修改名称。

在手机「设置 → 管理电脑」中直接比较每台电脑正在运行的 Agent Deck 版本。断开时显示上次读到的版本。请与本页顶部的**电脑端版本**对照，手机和电脑使用不同的版本号。

首页只显示在线电脑。可以在「管理电脑 → 默认显示」选全部在线电脑或指定一台。多台在线时，点首页左上角的电脑名称，或在下方性能条上左右滑动，就能临时切换。其他电脑的审批和完成提醒仍会送达。

![在手机上输入局域网地址并核对电脑](docs/images/pairing.png)

## 选择交互方式

| 场景 | 怎么开 | 实际行为 |
| --- | --- | --- |
| 只看进度 | 安装时加 `--monitor-only`，或菜单 `1` | 运行状态、完成提醒、电脑负载。 |
| 选择题、文字回复 | 默认安装或菜单 `2`，按需用 `3` 安装提问技能 | 在新会话里让 Codex 使用 `$codex-deck-ask` 发出普通问题。原桌面上部分原生提问只能在手机查看。 |
| 手机优先审批 | 菜单 `2` 后使用 `4` 配置可选钩子 | 仅处理 Codex 实际发出的受支持命令或文件补丁审批。手机离线时新请求直接留在电脑。可用菜单 `7` 提前交回。 |
| 手机和官方终端都能操作 | macOS 或 Linux 上用 `Codex-Terminal.command` 或 `sh Codex-Terminal.sh` 启动官方终端 | 受支持的审批和问题可任选一端处理，Codex 先接受的结果生效。只覆盖从该入口启动的会话。 |

普通桌面模式的审批钩子会先等待手机处理，无法保证 Codex 原生审批框同时出现。官方终端双端模式要求 CLI 支持 `app-server` 和 `--remote unix://`。登录、敏感问题、额外权限或无法完整展示的请求留在电脑处理。安装 Agent Deck 不会改变 Codex 的权限策略。

![一次命令审批示例，左侧显示内容，右侧提供操作](docs/images/approval.png)

### 什么时候响铃，什么时候自动消失

- **运行中**用绿色标记，**待回复**用黄色，**待审批**用红色。卡片一直显示用时、电脑名称和地址。左右滑动按整页停靠，底部并排显示各台电脑的 CPU 和内存。
- **审批**按队列处理。允许操作需要再次确认，不能靠倒计时自动同意。手机在线时可处理 30 分钟，超时交回电脑。手机退到后台会通知电脑，突然断网时有约 9 秒的检测窗口。断线前已送达的审批沿用原计时。
- **右上角的铃铛**汇总待审批、待回复和电脑端提醒。点一条可以查看详情。电脑端提醒可左滑删除，或点「清空提醒」。仍需在手机操作的审批和问答会留在队列中。
- **完成历史**由右上角的时钟图标打开。任务完成时会显示会话名称和来源电脑，30 秒后自动收起。左滑一条、点详情里的对勾或使用「一键清空」都可以移除记录。手机只保留最近 2 小时的未读记录，按任务实际完成时间计算，离线补发也遵守此规则。
- **手机设置**可分别设置提醒音、振动、应用音量和主题。面板前台保持常亮，仍可手动熄屏。支持电池状态、容量估算和换电池后重新测量。

## 日常使用与退出

桌面端在当前用户的 Codex 配置中注册一个本地 MCP 组件 `codex_deck_link`，只提供只读状态资源。没有系统登录启动项。Codex 加载组件后联动，部分版本要先打开一个本地会话。最后一个参与联动的进程退出后，服务自动关闭。Mac 关窗口或锁屏后应用可能仍在运行，完全退出用 `⌘Q`。

| 系统 | 默认安装目录 | 安装后打开设置 |
| --- | --- | --- |
| macOS | `~/.local/share/agent-deck` | 双击 `Start-macOS.command` |
| Windows | `%LOCALAPPDATA%\AgentDeck` | 双击 `Start-Windows.cmd` |
| Linux | `~/.local/share/agent-deck` | 执行 `sh ~/.local/share/agent-deck/Start-Linux.sh` |

也可以从安装目录运行 `install.py menu`。菜单 `8` 查看连接日志，`9` 停止联动并保留配对，`Q` 只退出设置。升级、撤销配对、彻底移除和完整命令见 [安装手册](docs/INSTALL.md)。

## 数据与兼容性

电脑端只读访问当前用户选定账户的 Codex 本地状态库和相关会话记录，向已配对手机提供状态、标题、提醒和所启用的交互内容。审批可能包含命令、路径和补丁。配对材料保存在本机 `~/.codex-deck`，各电脑独立生成证书。手机可保存配对资料和未读摘要。请只配对自己信任的设备。

项目依赖本地 Codex 的记录结构，客户端更新后可能需要适配。云端独有会话、远程容器和其他系统用户的记录不一定可见。已在 macOS 和 vivo 手机上验证过核心流程。Windows、Linux 的启动和硬件指标仍需更多实机验证。详情见 [排障说明](docs/INSTALL.md) 和 [Android 指南](docs/ANDROID.md)。

## 开发与许可

- `app/` 包含 Python 电脑端、可选交互组件和手机 WebView 页面。`android/` 包含 Android 原生代码与原生测试。`tests/` 包含电脑端回归测试。
- 在源码根目录运行 `python3 -IB -m unittest discover -s tests`。用 `python3 -IB scripts/package.py` 生成电脑端 ZIP。Android 签名与构建方法见 [Android 指南](docs/ANDROID.md)。
- 测试手机消息列表时，在有 Node.js、Playwright 和 Chrome 的开发环境中运行 `node tests/messages.cjs`。测试使用模拟数据，覆盖左滑、清空、审批保护、重启与两小时过期。
- 项目采用 [MIT + No Capture License 1.1](LICENSE)（`LicenseRef-MITNC-1.1`），属于源码可见许可，含使用限制。请按协议原文判断使用范围。依赖许可见 [第三方声明](THIRD_PARTY_NOTICES.md)。

Agent Deck 是独立社区项目，与 OpenAI 和手机厂商没有隶属关系。
