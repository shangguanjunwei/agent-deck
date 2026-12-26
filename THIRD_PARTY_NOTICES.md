# 第三方组件

电脑端在 `app/vendor/` 随附两个未修改的纯 Python wheel。程序直接读取本地文件，无需运行 `pip install`。这些包与各自的许可文本一起分发，各自适用原许可证。

| 组件 | 用途 | 许可 |
| --- | --- | --- |
| [tomli 2.2.1](https://pypi.org/project/tomli/2.2.1/) | 在不带 `tomllib` 的 Python 中解析 Codex 配置 | [MIT](app/vendor/tomli-LICENSE.txt) |
| [websockets 15.0.1](https://pypi.org/project/websockets/15.0.1/) | 可选的官方终端双端模式使用本机 WebSocket 连接 | [BSD 3-Clause](app/vendor/websockets-LICENSE.txt) |

原始文件的 SHA-256 如下。

```text
cb55c73c5f4408779d0cf3eef9f762b9c9f147a77de7b258bef0a5628adc85cc  tomli-2.2.1-py3-none-any.whl
f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f  websockets-15.0.1-py3-none-any.whl
```

Codex 客户端、账号、Python、OpenSSL、Android SDK、JDK 和可选的 JVM 测试依赖均由使用者另行提供。Agent Deck 是独立项目，与 OpenAI 和手机厂商没有隶属关系。

项目自身使用 [MIT + No Capture License 1.1](LICENSE)。协议模板来自 [the-shop/mitnc v1.1](https://github.com/the-shop/mitnc/tree/v1.1)。
