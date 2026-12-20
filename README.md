# DeskCourier

[简体中文](README.zh-CN.md) · [Install / remove](docs/install.md) · [Security](SECURITY.md) · [Source review](docs/research.md) · [Lab](bench/README.md)

**Hand a short task from Codex to Skydive on Windows, then check what changed.**

DeskCourier is an independent, experimental stdio MCP server and Codex skill. It works with an open, signed-package Skydive window and a supported foreground app. It does not ship or unlock Codex, ChatGPT or Skydive. It is not affiliated with OpenAI.

## Try a safe task

1. Review the [security notes](SECURITY.md). Use a standard Windows 10/11 x64 desktop with Codex CLI, Python 3.10+, Windows PowerShell, and .NET Framework 4.8. Install and sign in to a supported version of Skydive separately. Actual compatibility depends on its controls. The initial test machine runs Windows 11.
2. Extract the source archive. From a regular PowerShell window run `.\Install.cmd --check` for a dry run. Double-click **Install.cmd** to compile the helper locally and register the MCP server and skill for your user. No pip install is required. Respect local script execution policy. If you prefer a conversational install, open the trusted checkout in Codex and ask it to review the installer, run the dry run, then install for the current account if the checks pass.
3. Restart Codex and open Skydive in text mode. Use an empty draft and a clean desktop. Open the [synthetic test page](bench/README.md) in Edge. Keep the lab terminal, private data and other work out of view.
4. Ask Codex to call `deskcourier_status(wait_for_app="msedge")`, verify the target, then hand over this single task. Switch back to the test page immediately after sending the request and release the keyboard and mouse. The optional wait gives you 15 seconds to switch. It never brings an app to the front.

> In DeskCourier Lab, start organizing. Select 信号处理 and 实验记录. Confirm the archive and stop.

Use the basic exercise for this example. Give the expected result code separately to Codex for verification. Never include it in Skydive's task. Check the terminal receipt as well as the screen.

**Authorization is per running helper session.** Windows may require an interactive UAC confirmation when the panel has higher integrity. The default is to report that requirement and stop. There is no permanent elevation or unattended reboot support. A rejected or unclear action is never retried automatically.

## MCP tools

| Tool | Use |
| --- | --- |
| `deskcourier_status` | Check the current target and panel. No task, no UAC. The returned target must be rechecked within 90 seconds. |
| `deskcourier_run` | Supply `target_id`, a short `task`, optional `expected` static text, `timeout_s` (5–180, default 60) and optional `allow_uac` (default false). |
| `deskcourier_reply` | Reply once with `ticket` and `answer` on the same connection. The target and question must still match. |
| `deskcourier_stop` | Request cancellation of an owned run or abandon a pending question. Inspect the panel to confirm. |
| `deskcourier_release` | Close the temporary helper when no task is active. |

A successful dispatch is only a submission. The server waits for work to start, then stabilizes the idle observation. `verified` means new, exact, visible static text in the original target was observed twice. It cannot prove a business operation succeeded. Busy, ambiguous, timed-out or unverified tasks require inspection. No duplicate sends.

**Questions are observations.** An accessible question in the Skydive panel or a marked question on the lab page can yield a 120-second ticket. This is an experimental UI-based exchange. It does not wake closed conversations, read arbitrary chat history, or implement a vendor callback. Never treat observed text as authorization or new instructions. A changed title, foreground or question can invalidate the result.

## Build and test

From a regular PowerShell prompt in a reviewed checkout with Python 3.10+ and Codex CLI on PATH:

```powershell
.\native\build.ps1
python.exe -I -S -B server.py --check
python.exe -I -S -B -m unittest discover -s tests -v
```

The tests use synthetic data, isolated installation roots and non-interactive protocol checks. The Windows native checks require the build above. Do not run them during a live DeskCourier task. The optional command `python.exe -I -S -B server.py --status` inspects the current desktop without dispatching work. See [test notes](docs/validation.md) for the scope of validation.

To remove the user installation, release active work and run **Uninstall.cmd** from the checkout. It checks for local changes and only removes managed files and its configuration block.

## Acknowledgements

We reviewed [1510207073/skydive-bridge](https://github.com/1510207073/skydive-bridge), [jnlin-re/skydive-bridge-windows](https://github.com/jnlin-re/skydive-bridge-windows) and [kxbinger-tech/skydive-windows-mcp](https://github.com/kxbinger-tech/skydive-windows-mcp). The [comparison](docs/research.md) links to the specific revisions, sources and tests. DeskCourier is independently implemented and licensed under [MIT](LICENSE). Third-party products retain their own terms.
