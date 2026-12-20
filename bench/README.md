# 一份笔记，两种验收

这个页面只模拟归档。它不接触真实课程资料，不会启动浏览器或桌面助手。工作台仅使用 Python 3.10+ 标准库。每轮只监听本机回环地址，自动选择端口和随机路径。结果只写到当前终端。

## 启动一轮

在 DeskCourier 根目录打开普通 PowerShell。下例使用 Codex 自带的 Python，也可将 `$py` 改成其他符合版本要求的解释器路径。

```powershell
$py = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
& $py -I -S -B -X utf8 bench/lab.py --mode basic --runner deskcourier
```

需要测双向问答时，将上面的 `--mode basic` 改为 `--mode question`，新开一轮。

1. 打开本次 `URL`，确认标题为 **DeskCourier Lab**。把终端移出可见桌面，避免提前泄露答案和验收码。只把 `TASK` 交给操作方。DeskCourier 的 `expected` 参数单独使用 `EXPECTED=` 后的完整文字。
2. 点击 **开始整理**，为《采样与混叠》选择 **信号处理** 和 **实验记录**。基础题 `basic` 直接确认归档。问答题 `question` 点击 **下一步**，停在 `DC_QUESTION:` 提问行。
3. 问答题由 Codex 核对问题，再从本轮终端查 `ANSWER`。若本轮答案为 B，且收到对应的 DeskCourier 票据，使用 `deskcourier_reply` 传回本次 `ticket` 和 `answer` “选 B 组，确认归档后停止”。其他操作方式沿当前通道答复。无需让桌面助手查看终端。小组只能提交一次。
4. 成功时网页单独显示 `DC_DONE` 和随机码。核对整行与 `EXPECTED` 一致，并检查终端 `DC_RESULT` 的 `outcome` 为 `verified`。选错组会以 `wrong_group` 结束。中途需要停止时，先停止操作方，再用 Ctrl+C 结束工作台。

## 怎样做三方对照

分别以 `computer-use`、`skydive` 和 `deskcourier` 启动同种题，每轮重新启动，保持窗口大小、起点和任务指令一致。`--runner` 只标注操作方式，工作台无法辨认实际操作者。比较双向问答时，还应核实原通道确有提问和回复，单凭选对小组无法排除猜中。

| 结果字段 | 口径 |
| --- | --- |
| `elapsed_ms` | 服务端收到开始操作到最终提交或中断的毫秒数。包含问答等待，排除启动、打开页面和填报时间。未开始为 `null`。 |
| `question_ms` | 从生成问题到提交小组或中断的毫秒数，包含读题、回复与点击。未到提问阶段为 `null`。 |
| `attempts` | 有效提交课程和类型的次数，分类错误后的重试也计入。重复请求不会增加次数。 |
| `interventions` | 人工自报的额外介入次数，不计规定问答。回车跳过或加 `--no-prompt` 时为 `null`。只有明确填 0 才表示自报未介入。 |

## 单独测试工作台

```powershell
& $py -I -S -B -X utf8 -m unittest discover -s tests -p test_bench.py -v
```

测试用本机 HTTP 客户端模拟提交，覆盖三种标注、两种题型、答错、重放和来源检查。它不能验证浏览器的可访问性树、真实桌面操作或三方性能。
