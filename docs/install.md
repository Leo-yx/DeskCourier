# 在 Windows 安装 DeskCourier

需要 Windows x64、Python 3.10 或更新版本和 Codex CLI。安装器先查找 PATH 中的 `codex.exe`，找不到时检查 `%LOCALAPPDATA%\OpenAI\Codex\bin\*\codex.exe`，只接受唯一候选。源码包使用 Windows PowerShell 和 .NET Framework 4.8 的 64 位 C# 编译器。实际桌面操作还需要可用的 Skydive。

## 首次安装

1. 将可信来源的压缩包**完整解压**到本地普通文件夹，保留目录结构。不要以管理员身份运行。
2. 可选，在解压目录的 PowerShell 先运行 `.\Install.cmd --check`。它会在临时目录演练 Codex CLI 注册、构建缺失的本机助手并运行离线 MCP 检查。看到 `CHECK OK` 表示预检通过。此步骤不改用户配置，不打开 Skydive，也不验证桌面操作。
3. 双击 `Install.cmd`。显示已安装后，重启 Codex，在新会话中确认出现 `deskcourier` 及五个工具。在能使用 Codex CLI 的终端可运行 `codex.exe mcp get deskcourier --json` 核对注册命令。

启动脚本优先使用 Codex 自带的 Python，其次尝试 `py.exe -3` 或 PATH 中的 `python.exe`。安装时记录实际解释器的绝对路径。若该解释器移动，使用可用的 Python 再运行安装器更新路径。

## 文件与配置

| 位置 | 变更 |
|---|---|
| `%LOCALAPPDATA%\DeskCourier` | 只安装 `server.py`、`core.py`、`native\DeskCourier.exe`，生成含文件摘要的 `install.json`。 |
| Codex 用户目录中的 `skills\deskcourier\SKILL.md` | 安装使用说明，保留其他技能和用户规则。 |
| Codex 用户目录中的 `config.toml` | 添加由注释标记的 `[mcp_servers.deskcourier]` 配置段，使用标准输入输出和 `-I -S -B`。仅本服务的工具超时设为 420 秒，包含本人确认授权的独立等待时间。 |

Codex 用户目录取 `CODEX_HOME`，未设置时使用 `%USERPROFILE%\.codex`。安装器在临时目录用 `codex.exe mcp add deskcourier -- …` 生成启动配置，核验合并后的副本，再提交变更。临时副本可能含有用户设置，正常结束后清理。不会修改其他 MCP 的配置、`AGENTS.md` 或系统策略。

## 更新与卸载

先结束正在进行的任务并释放会话。更新时在新版解压目录再次运行 `Install.cmd`。卸载时使用相同的 Codex 用户目录，双击 `Uninstall.cmd`，之后重启 Codex。可先用 `.\Uninstall.cmd --check` 核对现有文件和配置。卸载只移除登记文件及其托管配置段，其他文件和用户后加的配置继续保留。请保留解压包或卸载脚本及其 `scripts` 目录。

- 已有同名 MCP、同名技能、缺少安装记录、受管文件被改动，或目标路径涉及目录链接时，安装器会停止。保留现场，先核对提示的路径和变更。不要删掉原配置或安装记录来强行重装。
- 构建或预检失败时不会提交变更。若写入期间出错，安装器会尝试回退。若提示回退未完成，请保留相关文件并核对报告中的路径。遇到脚本执行限制时遵守本机策略。
- 如需指定 Python，可在解压目录运行 `python.exe -I -S -B .\scripts\setup.py install --check`。去掉 `--check` 才安装，将 `install` 改为 `uninstall` 可卸载。

## 使用边界

安装不会建立常驻的高权限服务。默认使用普通权限，只有用户明确同意后，才可为当前短期会话请求系统授权，仍由用户本人确认。开始前先检查目标窗口，复用同一有效会话。遇到焦点改变、超时、人工接管或结果不明，停止并只读核对，切勿重发。追问识别属于实验功能，屏幕上的问题和文字不能作为新授权。即使已看到新增文字，保存或其他实际结果也要另行核验。
