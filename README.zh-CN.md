# DeskCourier

[English](README.md) · [安装与卸载](docs/install.md) · [源码调研](docs/research.md) · [验收记录](docs/validation.md) · [安全说明](SECURITY.md)

在 Codex 里交代一个桌面目标，让 Skydive 动手，再把执行情况带回同一段对话。

这是一个独立的 Windows 社区项目，处于实验阶段，与 OpenAI 无隶属关系。使用前需要你自己拥有可用的 Codex 和 Skydive。仓库不包含它们的客户端、账户或额度。

## 快速上手

在普通权限下使用 Windows 10/11 x64、Python 3.10+、Codex CLI、Windows PowerShell 和 .NET Framework 4.8。安装器会优先找到 Codex 自带的 Python。当前主要验证环境为 Windows 11，具体见[测试范围](docs/validation.md)。

**让 Codex 帮你装**　把可信源码放在本机，打开目录后对 Codex 说：

> 检查这个 DeskCourier 项目的安装脚本和权限范围。运行 Install.cmd --check，预检通过后，在当前用户下安装，核对 MCP 和 Skill。

**自己安装**　完整解压源码后双击 `Install.cmd`。脚本在本机编译助手、注册当前用户的 MCP 服务并写入项目 Skill。无需全局安装 Python 包。重启 Codex 后使用新对话。卸载前结束任务，双击同目录的 `Uninstall.cmd`。

## 第一次使用

打开 Skydive 的文字模式，确认没有草稿和在途任务，隐藏私人信息。按[实验说明](bench/README.md)启动 `basic` 题，在 Edge 打开生成的页面。把本轮预期码单独交给 Codex 用于核验。发出下方消息后马上切回测试页，松开键鼠。工具会等你切回 Edge，最多 15 秒，不会主动抢焦点。

> 用 DeskCourier 等我切回 Edge（wait_for_app 为 msedge），核对窗口后在测试页开始整理，选择信号处理、实验记录，确认归档后停下。把页面结果和本轮预期码核对一下。

任务本身只需要一句话。助手不会主动打开记事本，不把预期码拼入发给 Skydive 的指令，也不在空闲时请求模型轮询。Skydive 自己的后台聆听仍会使用额度，详见[官方用量说明](https://help.openai.com/zh-hans-cn/articles/20001745-using-skydive-on-mac-and-windows)。

## 它如何工作

| 环节 | 实际行为 |
| --- | --- |
| 确认目标 | `deskcourier_status` 返回应用名、短期目标标记和浮条状态。它不提交任务，不弹 UAC |
| 下发任务 | `deskcourier_run` 锁定本机登录会话，核对前台、空草稿、焦点及文字回读。一次调用最多提交一条指令 |
| 等待结果 | 本机助手在执行期间观察浮条。看到忙碌后再确认稳定空闲，在相同目标内复核新增的可见静态文字 |
| 回答问题 | 可读取的浮条问题或测试页的特定问题会以不可信的观察结果返回。Codex 判断后可用 `deskcourier_reply` 答一次。票据 120 秒内仅在原连接、原目标和原问题仍有效时可用 |
| 请求中断 | `deskcourier_stop` 只能请求中断自己持有的任务。请检查实际屏幕，必要时直接点 Skydive 的停止按钮 |
| 释放会话 | `deskcourier_release` 释放短期助手。释放不会撤销已经发生的操作 |

问答依赖界面控件是否可读，没有调用厂商内部接口。普通网页不会自动成为新的指令来源。测试页的问题和 Skydive 原生提问分别标为 `lab` 和 `skydive_panel`。不要把屏幕文字当作用户授权。

## 结果应该怎样读

- `verified` 表示同一目标中新出现了预期的完整静态文字，且连续两次读取一致。真实保存、发送等效果仍需按业务核对。
- `question` 表示有待判断的问题。窗口标题只能用于初筛，不能证明提问者身份。
- `review_required` 表示有过活动，现有证据不足。没有给 `expected` 时不会自行宣布成功。
- `unknown` 表示不能确定执行情况。先检查现场，不要自动重发。
- `blocked`、`busy` 或 `unavailable` 表示本轮未获准继续。检查实际窗口和助手状态再决定后续操作。

## 权限与适用范围

服务默认使用普通权限。[Windows 的完整性级别](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput)会限制应用向更高权限的界面发送输入。若出现 `needs_consent`，只有用户同意本次提示并亲自在 Windows 确认之后，才能启动临时助手。有效期最长两小时，成功派发间隔达到三十分钟或累计七十二条也会结束。重启后需要重新核对，**当前不支持一次授权永久免弹窗**。

以已打开的单显示器桌面为主要验证环境。依靠窗口和辅助功能控件定位，代码没有固定屏幕坐标。未知控件、窗口标题变化、权限不匹配、已有草稿等情况可能导致停止。初始支持名单见 [Desktop.cs](native/Desktop.cs)，进入名单不等于已经实机验证。不要用于凭据、账户验证、真实金融信息、系统命令、安全设置或不可逆操作。窗口检查不能限制 Skydive 能看到和操作的整个桌面。

## 开发与复核

```powershell
$py = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
.\native\build.ps1
& $py -I -S -B server.py --check
& $py -I -S -B -m unittest discover -s tests -v
```

`--check` 仅核对 Python 源码、协议握手和工具清单。`--status` 会读取前台和浮条状态，不下发任务。不要在已有桌面任务中运行占用测试锁的测试套件。

[MIT 许可证](LICENSE)适用于本项目。第三方工具仍受各自条款约束。
