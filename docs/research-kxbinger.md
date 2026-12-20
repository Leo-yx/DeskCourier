# Skydive Windows MCP 源码核查

核查对象为 [kxbinger-tech/skydive-windows-mcp 1.4.0](https://github.com/kxbinger-tech/skydive-windows-mcp/tree/295f0f3fc3073adae30da226c960d1fb46d2f611)，提交 `295f0f3fc3073adae30da226c960d1fb46d2f611`。仅静态阅读该提交的源码和测试，未编译、安装、执行第三方测试或操作桌面。下列控件名和时间值都来自该版本，本机适配性待验证。

**DeskCourier 首先应区分提交尝试、面板活动和目标结果。** 这里的 MCP 回传来自桥接器对本机控件的观察。源码未提供读取 Skydive 自然语言回复的接口。举例说，昵称出现在编辑框里可以说明文字已填入，无法据此确认公共主页已经保存。

## 从窗口识别到结果核验

| 环节 | 实现与证据 | 对 DeskCourier 的意义 |
|---|---|---|
| 识别目标 | 普通任务要求 PID 和完整标题，或显式按唯一标题解析。提交前校验窗口句柄、PID、进程启动时间、可见性和标题。该仓库还排除了 ChatGPT、Codex 等目标。[窗口绑定](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Workflow.cs#L54-L92) · [按标题解析](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/QuickRun.cs#L26-L63) | 区分启动指令时的前台窗口和实际业务目标。不能从此仓库推断本机支持哪些目标。 |
| 识别面板 | 核对包族、程序路径、当前会话和唯一进程。区分覆盖层 `OpenAI.Skydive.Overlay`、宿主 `WinUIDesktopWin32WindowClass` 与焦点子窗 `InputSiteWindowClass`。[面板定位](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Panel.cs#L41-L70) | 看见浮层只表明有窗口，仍需核对实际编辑器、焦点和归属。 |
| 读取控件 | Windows UI Automation（UIA）筛选同进程、可见、非密码、已启用且可聚焦的 Edit 或 Document，要求编辑器唯一。读取优先 ValuePattern，备用 TextPattern。中英文标签区分折叠、语音、忙碌和提交。[状态采集](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/SkydiveUI.cs#L20-L74) | 每个宿主在枚举后只检查前 120 个后代，靠标签识别也会受版本影响。遍历不完整、标签不认识或读取失败时，建议返回未知并停止。 |
| 暂存与提交 | 发现语音、忙碌或已有草稿就拒绝写入。后台路径要求同宿主的唯一提交按钮、编辑器与按钮的 RuntimeId 不变，目标仍在前台。每约 125 ms 回读草稿，连续三次全等且已过 780 ms 才提前结束等待，提交前再次核对。[控件身份](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/SkydiveUI.cs#L95-L150) · [草稿与提交](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/SkydiveUI.cs#L179-L219) | 先把草稿全文读回，再决定能否提交。面板状态、用户输入或目标发生变化就停止。 |
| 等待与判定 | 常规操作每轮休眠 175 ms。见过忙碌后，空闲或隐藏需持续至少 720 ms，表单草稿为 2,300 ms。还要观察到新的目标证据，并在结束时复查。检测到语音或异于本次草稿的非空内容时交还控制。[面板观察](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/SkydiveUI.cs#L220-L245) · [等待条件](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Workflow.cs#L118-L158) | 短暂空闲、面板消失或输入框清空，单独看都不足以判断完成。漏采忙碌也可能超时，不能据此重发。 |

目标证据取自目标窗口 UIA 子树中任一可见、非密码控件的精确 Name 或 Value。开始前若已匹配则停止，核验后若证据消失，宿主将结果降为 `postcondition_lost`。**单个字符串无法证明控件身份、整张表正确或保存生效。** 对保存类任务，应在授权范围内回到展示页，核对指定账号及目标字段。[匹配范围](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Workflow.cs#L93-L106) · [返回前复核](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Runner.cs#L145-L161)

## 回传与会话边界

- `submitted` 在调用提交动作之前就置为真，含义是可能已经发出。即使随后报错，也不能自动重发。`idle_unverified` 表示恢复空闲但未达到核验条件。`review_required` 可以正常返回 MCP，同时 `ok` 和 `verified` 仍为假。取消请求与确认停止也有不同字段。[状态与停止](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Workflow.cs#L132-L188) · [MCP 封装](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Server.cs#L73-L107)
- 同一桌面用命名互斥锁排斥并发操作。可复用助手按线程与轮次区分，依赖宿主元数据及本地会话文件新增事件。上游文件格式变化会影响复用。DeskCourier 宜优先复用已经授权且有效的本机会话，无需为此引入会话历史读取。[轮次识别](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/TurnScope.cs#L11-L76) · [复用条件](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/TaskHelper.cs#L74-L115)
- 仅在请求保留回执时，把规范化结果按随机任务 ID 写到当前用户本地目录。临时文件落盘后再改名，写入失败单独报告。[回执存储](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/QuickRun.cs#L66-L119)

## 测试、部署与许可证

建议先模拟“开始前已匹配、用户接管、提交后异常、短暂停顿又工作、目标证据消失”，逐项断言是否提交、是否核验和是否允许重试。上游的[模拟端点测试](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/qa/Tests.cs#L39-L74)与[重名和最小化窗口测试](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/qa/window_checks.py#L94-L117)分层验证。[进程生命周期测试](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/qa/lifetime.py#L1-L16)使用替代端点，不能证明真实 UIA 适配。独立实机自测则使用[专用随机码窗口](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Demo.cs#L18-L61)，并要求[恰好一次正确点击](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/src/Runner.cs#L162-L168)。本次未运行这些测试。

安装器会在用户的 Codex 目录部署程序、声明和技能，并向配置、规则追加托管段。安装和卸载前备份已有配置，逐文件校验，失败尝试回退。卸载会拒绝移除被改动的托管内容，保留用户后续追加的内容、备份和回执。建议借鉴冲突检查及逐字节还原测试，默认保留用户已有配置。[部署范围](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/installer/Installation.cs#L34-L77) · [变更与回退](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/installer/Installation.cs#L121-L176) · [卸载测试](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/qa/SetupTests.cs#L63-L97) · [保留文件](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/SECURITY.md#L13-L15)

仓库采用 [MIT 许可证](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/LICENSE#L1-L21)，另列出 [1510207073/skydive-bridge 的 MIT 声明](https://github.com/kxbinger-tech/skydive-windows-mcp/blob/295f0f3fc3073adae30da226c960d1fb46d2f611/THIRD-PARTY.txt#L1-L27)。本次独立归纳设计，未复制实现。若后续分发包含原代码或其实质部分的版本，应保留适用的版权和许可声明。
