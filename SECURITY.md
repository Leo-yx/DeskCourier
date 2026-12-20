# Security and operational boundaries

DeskCourier is an experimental local UI adapter. Use only low-risk, reversible tasks on an unlocked, private Windows desktop you control. Keep other tools and users off that desktop during a run. Test it first with the included synthetic lab.

## Trust boundary

- The local stdio client is trusted to hold the user's authorization and to choose an appropriate task. Never connect an untrusted MCP host. A natural language request can induce actions elsewhere on screen. No prompt, window filter or label check creates a sandbox.
- Use a standard account context for the MCP server. Its status operation never requests elevation. An optional short-lived helper requires explicit consent when the Skydive control has higher integrity. This repository does not change UAC policy, install a system service, schedule a task, add startup entries, or preserve elevation across restarts.
- Only the Windows Store package family and expected Skydive binary suffix are accepted as the input destination. The sender checks foreground identity, desktop, control type, draft content and focus. Other applications are identified by a limited list of process names and fingerprints. An executable name, page title, native label, process ID or accessibility tree cannot authenticate the contents of a page.
- The ordinary host and its temporary helper check the connecting process IDs and share a per-launch pipe. The elevated end can observe the Skydive panel, submit one short instruction at a time to that panel and request Stop for its own work. It exposes no file, shell, arbitrary keystroke or coordinate command. Elevated code still runs with administrative privileges. Build from a reviewed, trusted local checkout and check the exact path in any Windows consent dialog. Do not approve unexpected requests. No executable in this source release is signed by OpenAI.
- The connection keeps a temporary authorization for at most 2 hours, 30 minutes without a successful dispatch, or 72 successful dispatches. Release it promptly. Another MCP process does not inherit it. A lost transport can leave a draft or a running Skydive task.
- The local test site listens only on the loopback interface with a random path. Only use the URL printed by the current test. A page imitating its title or question format is untrusted.

## Handling uncertainty

If a person takes over, a window changes, or a result is unclear, inspect the actual application. Never automatically resend or assume a cancelled ticket undoes the action. Use Skydive's own Stop button when needed. A stop request, timeout, MCP shutdown and release are different from confirming a task ended. Keep user authentication, financial accounts, security settings, system commands, sensitive data and irreversible actions outside this bridge.

The bridge does not store screenshots, request bodies or credentials. It reads selected UI metadata and, for matching, visible static labels in memory. Returned results can include short on-screen questions. Your MCP client may keep prompts, responses and terminal history. Skydive can see the visible screen and uses your account entitlement. The local bridge adds no analytics. Don't publish logs containing private details.

## Reporting

For security problems, use a private report to the maintainer where available. If you cannot reach them privately, open an issue requesting a contact method without including the problem details. For compatibility bugs include only the OS build, app version, state and a synthetic reproduction. Never attach tokens, live screen recordings, private paths or account details.
