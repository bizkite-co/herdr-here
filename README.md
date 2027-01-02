# herdr-here

One Herdr server, one workspace per directory, opened from Windows Terminal.

Windows Terminal keeps the tabs and panes. Herdr keeps the shells alive after a tab closes. A new tab stays the plain WSL profile. A second profile, colored `#89b4fa`, is the same shell with a Herdr tab title. Run `herdr-here` in that tab when a pane is an agent chat. `herdr` still opens the dashboard.

## Install

From Debian, Ubuntu, or another WSL distro:

```bash
uv tool install herdr-here
```

That puts `herdr-here`, `herdr-dash`, `has`, and `herdr-here-install` on `PATH`. `uv` installs those commands and does not run them, so it cannot see your Windows user or edit Windows Terminal by itself. The first `herdr-here` runs `herdr-here-install`, writes the profiles, and then attaches. Run `herdr-here-install` on its own when you want the profiles before you attach.

To install a checkout instead:

```bash
uv tool install --from ~/repos/herdr-here herdr-here
```

`herdr-here-install --dry-run` prints what it found and writes nothing. `--no-yazi` and `--no-history` skip those optional pieces. A checkout can still run `python3 install.py`. The installer does not make the Herdr profile the Terminal default. If an older install did, the next run puts the default back on the plain distro profile.

Herdr itself is separate. Install it before opening the new profile: <https://herdr.dev>.

## What the installer detects

It does not assume the Windows username matches the Linux username.

- Linux user and home come from the account running the installer.
- The distro name comes from `WSL_DISTRO_NAME`.
- The Windows username, profile, and `%LOCALAPPDATA%` come from `cmd.exe`.
- It looks for Windows Terminal settings in the Canary, Preview, and Stable store packages, and in the unpackaged `%LOCALAPPDATA%\Microsoft\Windows Terminal\settings.json`.
- If a plain profile for this distro already exists, the new profiles copy its font, color scheme, and icon.
- The profile `startingDirectory` is the Linux home (`/home/<user>`). A Windows path in that field is passed to `wsl.exe --cd` and fails when the path is not a Windows directory.

Re-running the installer updates the same two profiles. Their ids stay `{c4e8a1f2-7b63-4d15-9e40-6a2f8c91d0e7}` and `{d5f9b203-8c74-4e26-af51-7b309da2e1f8}`. The first settings change keeps a `settings.json.herdr-here.bak` beside the original.

## Daily use

Open the `<Distro> Herdr` profile, or split a pane. That pane is a normal shell in the directory it was split from. It does not start Herdr.

Run `herdr-here` in a pane when that pane is an agent chat. Yazi, LazyGit, and ordinary commands stay ordinary shells. A split of a Herdr pane is another shell in that directory, not another attach to the workspace.

Run `herdr-here --status` or `herdr-here -s` to check whether the current shell is attached. It prints `herdr-here: attached` and exits successfully inside a Herdr pane; it prints `herdr-here: not attached` and exits with status 1 in a plain shell.

`has` starts the agent inside that one session, then attaches. The name follows `herdr agent start`.

```bash
has grok -c
has codex
has agy
has --update codex
```

Arguments after the agent name are passed through. A directory keeps one Herdr session. If that session is already attached in another pane, `has` and `herdr-here` stop instead of opening a second one. If that session is already in a different agent, `has` stops and leaves it alone. If it is already in the same agent, `has` attaches and does not start a second copy. A shell that is still drawing its prompt is waited on. If it never becomes a free shell, `has` attaches the session and does not type the agent command into it.

`has` keeps a local run history in `${XDG_STATE_HOME:-~/.local/state}/herdr-here/agents.jsonl`. `has recent` reruns the last recorded agent and its arguments for the current directory. Direct agent runs record their stop time when they exit. For agents started in another Herdr pane, the next `has` invocation records when it first notices that Herdr no longer lists the agent.

`has --update` runs `codex update` before starting Codex. These forms are equivalent, and `has recent --update` does the same for a recorded Codex run:

```bash
has --update codex
has codex --update
has recent --update
```

`--update` is only supported for Codex. Other agents exit with an error. Ordinary `has codex` does not update. If `codex update` fails, `has` stops and does not launch the agent. If Codex is already on PATH but stops at a startup prompt, exit that prompt and retry with `has --update codex`.

To copy text from a Herdr pane, hold Shift while dragging over the text. Herdr copies the selection automatically with its default `copy_on_select` setting.

From a pane that is already attached, `herdr-here` in another directory moves that pane to the workspace for the new directory.

A Windows path works too: `herdr-here 'C:\Users\me\repos\some-project'`.

Detach with `ctrl+b q`. A literal `ctrl+b` is `ctrl+b ctrl+b`. Closing the tab leaves the shell running. `herdr-here` in that directory attaches to it again.

`herdr-dash` opens a full-pane dashboard showing all workspaces, git branch and sync statuses, live agent states, and whether each workspace is currently attached to a Windows Terminal pane. Press Enter to attach the current terminal pane, or `t` to open a new tab. `ctrl+b` then `D` closes the selected workspace after confirmation. That removes it from Herdr and stops the shell in it. It does not delete the repository.

In Yazi, `g` then `r` opens the hovered directory in Herdr. `g` then `h` is still Go home.

## Continue a session from Slack

`herdr-slack` relays every agent that herdr runs, so you can read replies and answer from your phone. Each project folder gets a private channel. The terminal stays usable.

Agent output is stored in Slack, so list only projects whose content may go there. The one Slack member you name can prompt and press keys in your agents, which run commands on your machine.

```bash
uv tool install 'herdr-here[slack]'
herdr-slack manifest          # paste into https://api.slack.com/apps to create the app
```

Enable Socket Mode, create an app-level token with `connections:write`, and install the app to your workspace. Then run `mkdir -p ~/.local/share/herdr-slack` and create an `env` file in it, readable only by you (`chmod 600`):

```
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
SLACK_USER_ID=your member ID (Profile, then Copy member ID)
HERDR_SLACK_PROJECTS=project-folder,another-folder
```

`*` relays every project. Run `herdr-slack` to try it. To start it with your distro (systemd required):

```bash
mkdir -p ~/.config/systemd/user
herdr-slack service > ~/.config/systemd/user/herdr-slack.service
systemctl --user daemon-reload
systemctl --user enable --now herdr-slack
loginctl enable-linger
```

Type in the channel to reach the session running there. When a project has more than one, reply in a thread on a message from the one you mean. Plain text prompts the agent, attached files are saved on your machine and their paths are sent to the agent, `!screen` shows its terminal and `!keys <key...>` presses keys. When Claude Code asks questions, reply with one number per question, such as `2 1,3`.

### Images

When a reply names a PNG, JPEG, GIF or WebP file in the project folder or the temp folder, the image is uploaded to the channel. Files elsewhere are never uploaded.

### Read a reply aloud

Tap **▶ Listen** under a reply, or add a 🔊 reaction to any message, and the audio is posted to the channel, in parts for a long reply. It is made on your machine with [Kokoro](https://github.com/thewh1teagle/kokoro-onnx), so the text is not sent to a speech service.

```bash
uv tool install 'herdr-here[slack,voice]'
```

Download `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the [model release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) into `~/.local/share/herdr-slack/voices/kokoro/`. To change the voice, set `HERDR_SLACK_VOICE` in the env file to a Kokoro voice name, or a blend such as `am_michael:0.6,am_fenrir:0.4` (the default).

For a Microsoft Edge voice, set `HERDR_SLACK_VOICE=edge:en-US-AndrewNeural`. It is much faster on a machine without a GPU in use, but it **sends the text you listen to to Microsoft**, through [edge-tts](https://github.com/rany2/edge-tts), an unofficial client that could stop working. Kokoro takes over if it fails.

To listen without waiting for a file, set `HERDR_SLACK_SERVE=address:port` to a private address of this machine, such as its [Tailscale](https://tailscale.com) address. Replies then get a **▶ Read** button in place of Listen. It opens a page served by the bridge that shows the reply formatted and reads it with the device's own voice, so no audio file is made. Your phone must be on the same private network. Anyone who can reach the address and has a reply's link can read that reply, so never bind it to a public one.

To serve the page over https, bind it to `127.0.0.1:8765`, run `tailscale serve --bg http://127.0.0.1:8765`, and set `HERDR_SLACK_READER_URL` to the `https://…ts.net` address that command prints.

Claude, Codex, Grok and Antigravity replies are read from their logs and keep their formatting. Other agents show the terminal screen. Add custom emoji named `agent-claude`, `agent-codex` and so on to give each agent its own icon.

### Other ways to do this

Other tools bridge agents to phones and chat, including several for Herdr and Herdr's own phone app. See [how they compare](docs/markets/herdr-slack.md) before choosing.

## Why these tools

`herdr-here` is bash. It runs at the start of a pane, and a package manager there would be another thing that has to work before the shell does.

`herdr-dash` and `herdr-here-install` are Python 3, standard library only (using curses, json, fcntl, and subprocess). They require zero external dependencies. Only the optional `herdr-slack` command has one. Publishing entry points is what makes `uv tool install herdr-here` work.

## Release

Versioning goes through [verkit](https://github.com/bizkite-co/verkit). The version string lives in `pyproject.toml`. `verkit release` bumps it, commits, tags `vX.Y.Z`, and pushes. Pushing that tag runs `.github/workflows/publish.yml`, which builds the package and uploads it to PyPI with trusted publishing.

```bash
mise run install
mise run release patch   # or minor / major
```

`verkit tag` tags the version already committed, without bumping it. Use that for the first upload of `0.1.0`. Later uploads use `verkit release`.

## Layout

| Path | Role |
|---|---|
| `src/herdr_here/share/herdr-here` | Create or resume the workspace and direct-attach |
| `src/herdr_here/share/has` | Start one agent inside that session, then attach |
| `src/herdr_here/share/herdr-dash` | Open the dashboard in the matching Terminal build |
| `src/herdr_here/share/yazi-keymap.toml` | Optional `g r` keymap |
| `src/herdr_here/install.py` | Detect this machine and write the Terminal profiles |
| `src/herdr_here/slack/` | Slack relay: herdr client, log readers, questions, relay, and a thin command |
| `src/herdr_here/share/slack/` | Slack app manifest and systemd unit |
| `pyproject.toml` | Package metadata. verkit bumps `version` here |
| `mise.toml` | `mise run release` calls `verkit release` |
| `.github/workflows/publish.yml` | Publishes a `v*` tag to PyPI |

The installer copies the scripts to `~/.local/bin`. Pane history is turned on in `~/.config/herdr/config.toml` when that line is absent.
