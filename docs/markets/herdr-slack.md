# Market notes: herdr-slack

Checked on 2026-12-29 from each project's README or product page. Nothing here was
installed or code-reviewed. "Not stated" means the pages read did not say, not that
the feature is missing. Recheck before relying on any of it.

## Short answer

Bridging coding agents to Slack is not new, and neither is doing it for Herdr.
Several projects already do it. What `herdr-slack` offers is a particular
combination:

- It relays every agent already running in Herdr, with no hooks or relaunch.
- Claude Code, Codex, Grok and Antigravity replies come from the agent's own log,
  so headings, lists and tables survive. Other agents show the terminal screen.
- One private channel per project that reads like a chat, with each message
  signed with the agent's name and icon. Threads are only needed when a project
  has two sessions.
- Claude Code's multi-question dialog can be answered in one reply.
- Files attached in Slack are saved locally and their paths sent to the agent.

None of the projects below states that whole combination. That is a statement
about their READMEs, not a tested comparison.

## Herdr projects with Slack

| Project | License | What it states | Differences from `herdr-slack` |
|---|---|---|---|
| [egemenyildiz/herdr-slack](https://github.com/egemenyildiz/herdr-slack) | Apache-2.0 | Two-way, Socket Mode, no relaunch, approves menus, can launch agents. Tested with Claude and Cursor. | One card per agent on the Home tab; terminal output rather than transcripts |
| [natori-hrj/herdr-hail](https://github.com/natori-hrj/herdr-hail) | Apache-2.0 | Slack and Discord, two-way, no relaunch, tap-to-approve buttons. Calls itself an MVP. | Posts when an agent is blocked; reads the screen |
| [lsisoft/herdr-telegram-slack-bridge](https://github.com/lsisoft/herdr-telegram-slack-bridge) | MIT | Slack and Telegram, two-way, a thread per pane alert | Alert-driven; also handles tmux |
| [omriza/goat-herdr](https://github.com/omriza/goat-herdr) | MIT | Alerts to many services | Slack is one-way |
| [tntpgh/herdr-control](https://github.com/tntpgh/herdr-control) | MIT | Two-way Slack questions | Archived |
| [Captain-Sangam/herdr-slack](https://github.com/Captain-Sangam/herdr-slack) | MIT | A Slack panel inside the Herdr macOS app | A different thing: reads your Slack from the desktop |

The [Herdr mods gallery](https://herdr.dev/gallery/?type=mods) also lists a
"Slack" mod that was not identified. The gallery was not read in full.

The name `herdr-slack` is already used by at least two of these repositories.
Our command has that name; the package is `herdr-here`.

## Slack bridges without Herdr

| Project | License | What it states |
|---|---|---|
| [nexuslrf/ccslack](https://github.com/nexuslrf/ccslack) | MIT | tmux based; Claude Code, Codex, Gemini, Cursor and others; a channel per session |
| [qianheng-aws/claude-slack-bridge](https://github.com/qianheng-aws/claude-slack-bridge) | MIT | Claude Code only; can attach a running session through tmux; approval buttons |
| [flyingImer/claude-channel-mux](https://github.com/flyingImer/claude-channel-mux) | Apache-2.0 | Slack and Telegram, Claude Code and Codex; runs its own sessions |

## Not using Slack

| Product | What it states |
|---|---|
| [Herdr's own phone app](https://herdr.dev) | iPhone, iPad and Android, direct over SSH or a VPN, free, voice dictation. The site says the older Herdr TUI is not compatible with it. |
| [Claude Code Remote Control](https://code.claude.com/docs/en/remote-control) | Claude app and web, continues a running session, Claude only, via Anthropic's servers |
| [Happy](https://github.com/slopus/happy) | MIT; own iOS, Android and web clients; Claude Code, Codex and others; end-to-end encrypted; large user base |
| [Omnara](https://github.com/omnara-ai/omnara) | Apache-2.0 agent platform, reachable from Slack; runs its own agents |

Vendors also offer their own agents inside Slack (Claude, Devin, Copilot, Cursor
and others). Those generally start new tasks and do not continue a terminal
session. This comes from roundup articles, not vendor documentation.

## How sessions get connected

| Project | What a session needs, as stated |
|---|---|
| `herdr-slack` | to be running in Herdr, however it was started |
| egemenyildiz/herdr-slack, natori-hrj/herdr-hail | to be running in Herdr |
| lsisoft/herdr-telegram-slack-bridge | a Herdr plugin; its direct Claude and Codex path needs a notify hook |
| nexuslrf/ccslack | a tmux window it starts, or a past Claude session it resumes |
| qianheng-aws/claude-slack-bridge | a command typed inside the session, which must be in tmux |
| flyingImer/claude-channel-mux | to be started by its own daemon |
| Claude Code Remote Control | `/remote-control` in the session |
| Happy | to be started as `happy claude` or `happy codex` |
| Herdr's phone app | to be running in Herdr |

## When something else is the better choice

- You want to see the terminal itself on your phone, or keep messages off a third
  party's servers: look at Herdr's own app.
- You use only Claude Code: Remote Control is built in.
- You want a polished dedicated mobile app: look at Happy.
- You want approval buttons in Slack today: look at the Herdr bridges above.

## Concerns about our approach

- **Slack stores the conversation**, including attachments. List only projects
  whose content may go there.
- **The allowed Slack member can run things** on your machine through the agents.
- **Agent logs are not a public interface.** A new agent version can change the
  format or its dialogs and break parsing or key presses.
- **Questions are handled for Claude Code only.**
- **Text-to-speech** runs locally on request (a reaction). It is slower than a
  speech service. None of the products read states that they have it.
- **Slack is a dependency.** Plans, limits and API terms can change. The log
  readers and question handling do not depend on Slack, so another chat service
  such as Zulip could replace the posting layer.
- **Lightly used.** It has been tried by one person on WSL.

## Open questions

- Does Herdr's phone app work with the Herdr version this project uses?
- Which of the Herdr bridges handle questions and formatting well in practice?
- Is it worth contributing the log readers to an existing bridge instead?
