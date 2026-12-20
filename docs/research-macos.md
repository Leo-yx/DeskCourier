# macOS 参考实现如何判断一次委托已经完成

静态审阅 [1510207073/skydive-bridge 固定提交 6ace448](https://github.com/1510207073/skydive-bridge/tree/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c)。只读源码、测试及仓库样例，未构建、运行第三方测试或操作桌面。[MIT 许可证](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/LICENSE#L1-L21)覆盖桥接程序和演示应用。本报告未引入上游代码。

**DeskCourier 最值得借鉴的是把发送、执行、验收分开。** 示例中一次任务耗时 7.073 秒，目标程序的按钮还写下了正确的随机码。这份[上游记录](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/docs/demo-result.json#L8-L20)只说明一次演示的结果，无法据此估算 Windows 的等待时间或成功率。

## 从提交到验收

| 阶段 | 实现与证据边界 |
| --- | --- |
| 识别目标 | Swift [检查 Skydive 的路径、签名与进程唯一性](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/SkyAX.swift#L69-L85)。业务应用按 bundle ID 选唯一进程，读取聚焦窗口或主窗口。提示词要求留在目标应用内，[作者明确说明这不构成系统隔离](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L367-L378)。 |
| 发送 | [写入前后复查焦点及内容，定向向 Skydive 进程投递回车](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/SkyAX.swift#L247-L290)。此时只能确认已投递按键。提交助手超时、返回码异常或输出无法解析时，[上层保留 submitted=null](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L318-L330)，应先核对现场再决定后续动作。 |
| 执行 | [轮询状态](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L134-L183)，每轮另等 130 ms。先见到 `Working`，随后编辑框可用或启动器关闭，且连续空闲至少 480 ms，才触发验收。短任务若在两次采样之间完成，可能一直等到超时。PID 或权限变化、草稿或语音介入会中断观察。 |
| 验收 | [执行前排除已有预期文本，结束后复查目标 PID](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L249-L267)。未指定文本或没有匹配时返回 `idle_unverified`。[检索最多 750 个辅助功能节点](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/SkyAX.swift#L147-L175)，包含标题和输入框的子串。若输入框刚出现“629”，即便计算结果是“1629”，也可能通过。相同进程切换窗口后也可能命中。 |

## 超时与停止

- [普通任务默认 30 秒，允许 5–45 秒，自测 25 秒](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L361-L388)。[计时从调用提交助手前开始](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L269-L292)，包含提交耗时，排除之前的准备。[单次助手调用](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L39-L60)另设提交 8 秒、其他 4 秒的超时。监控在状态查询后检查截止时间，停止和清理也会继续耗时。因此 30 秒不能当作外部调用的硬上限。
- [非阻塞文件锁与随机任务号](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L71-L107)限定取消文件的作用范围。[异步取消](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L337-L346)同步设置线程事件，并在锁中任务号仍匹配时写入取消文件。[原生助手](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/SkyAX.swift#L210-L230)复查任务号和取消标记，回车前还有一次检查。仅收到取消请求时无法断言操作已停止。
- 取消或超时时，监控仅在观察到工作中才尝试按 Stop。[停止确认](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L110-L131)最多采样 12 次，每次先等 150 ms，要求连续两次空闲。[超时仍返回 timeout](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L153-L176)。提交后的取消则要求停止成功且未观察到预期结果。没有提供预期文本时，后半条件恒成立，已经发生的写入仍可能保留。

## 怎样验证测试本身

[单元测试](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/tests/test_bridge.py#L80-L135)模拟了状态变化、停止不确定和提交超时。真实桌面另有三条检查路径，成功含义不同。

| 检查 | 可能误读 | DeskCourier 可直接采用的验收思路 |
| --- | --- | --- |
| [MCP 默认检查](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/tests/mcp_check.py#L83-L108) | 读到结构化状态即可走到 done，[据此置 ok](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/tests/mcp_check.py#L124-L129)。即使 ready 为假，传输检查也可能通过。 | 分别报告通信连通、可接受任务、业务完成。 |
| [取消自测](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L151-L175) | 要求延迟 8 秒操作，停止确认后再等 9 秒。[回执值比对](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/src/server.py#L235-L248)把无回执和错误值都判为未匹配。填入错误码并点击后，仍可能被判取消成功。 | 分开检查输入事件、按钮次数和结果值，未匹配不能证明零副作用。 |
| [Codex 实机测试](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/tests/codex_check.py#L70-L117) | 同时要求随机码界面回显和目标程序回执。证据比单独查文本强，但[每次点击会覆盖同一回执](https://github.com/1510207073/skydive-bridge/blob/6ace44880e3ee2d3bb5e3090cc41b9ed60d03a7c/fixture/SkydiveFixture.swift#L228-L247)，两次正确点击也能通过。 | 为每个任务生成唯一随机码，目标端逐条追加动作记录。断言目标窗口一致、正确动作恰好一次，并覆盖重复点击、同进程切窗、仅输入回显和迟到回执。 |
