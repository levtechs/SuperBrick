# Using SuperBrick with an agent

SuperBrick ships an MCP server and a design skill. With both installed, an agent such as Claude
Code or opencode can build in your project while you watch in the app. Every change the agent makes
comes to you as a draft, and you accept or reject it in the **Agents** tab.

## 1. Connect the MCP server

The `sb` program inside the app is also the MCP server (stdio):

| Installed from | `sb` path |
|---|---|
| The DMG | `/Applications/SuperBrick.app/Contents/MacOS/sb` |
| Source (`tools/install.py`) | `~/.local/bin/sb` |
| The Linux tarball ([below](#linux-headless)) | `<where you unpacked it>/bin/sb` |

**Claude Code**:

```sh
claude mcp add superbrick -- /Applications/SuperBrick.app/Contents/MacOS/sb mcp --user claude
```

Or put this in a project's `.mcp.json`:

```json
{
  "mcpServers": {
    "superbrick": {
      "command": "/Applications/SuperBrick.app/Contents/MacOS/sb",
      "args": ["mcp", "--user", "claude"]
    }
  }
}
```

**opencode**, in `opencode.json`:

```json
{
  "mcp": {
    "superbrick": {
      "type": "local",
      "command": ["/Applications/SuperBrick.app/Contents/MacOS/sb", "mcp", "--user", "opencode"],
      "timeout": 120000
    }
  }
}
```

Newer opencode versions nest servers one level deeper, as `"mcp": { "servers": { "superbrick": … } }`.
Check [opencode's MCP docs](https://opencode.ai/docs/mcp-servers) for the version you run.

The [opencode plugin](https://github.com/levtechs/opencode-superbrick) adds a live 3D view of the
project beside the chat.

Any other MCP client works the same way: run `sb mcp --user NAME` over stdio. Scripts can also call
the same eight tools from the command line, for example `sb P.sb --user NAME look '{}'`
([reference](SETUP.md#agent-tools)).

### Linux (headless)

Agents on a Linux machine can use SuperBrick without the window. Each release has a
`superbrick-VERSION-linux-x86_64.tar.gz` holding `bin/sb`, the same command line and MCP server
as the Mac app (no Studio renders). It needs a Vulkan GPU driver and, for connect, hinge,
instructions and checks, a Python with NumPy and Pillow:

```sh
gh release download --repo levtechs/SuperBrick --pattern '*linux-x86_64.tar.gz'
mkdir -p ~/.local/opt && tar -xzf superbrick-*-linux-x86_64.tar.gz -C ~/.local/opt
ln -sf ~/.local/opt/superbrick-*-linux-x86_64/bin/sb ~/.local/bin/sb
python3 -m venv ~/.local/share/SuperBrick/python
~/.local/share/SuperBrick/python/bin/pip install numpy pillow scipy
sb setup --library   # downloads the LDraw parts library (about 147 MB)
```

SuperBrick finds that Python and the library on its own. Pictures are drawn with Vulkan on the
GPU. A running `sb mcp` holds graphics memory only while it draws, and lets go of the GPU after
90 seconds without a picture (`SB_GPU_IDLE=<seconds>` changes that; `0` keeps it). To keep it off
a card other jobs need, set `SB_GPU` in the server's environment: a number picks a GPU in PCI bus
order (the same order as `nvidia-smi`), other text matches part of a GPU's name or bus id, and
`cpu` draws on the CPU (slower; needs Mesa's lavapipe). Open the projects it makes in the Mac app
to review the drafts. To build the tarball yourself, run `tools/release-linux.sh` on Linux.

## 2. Pick a name for each agent

`--user` names the agent, and each name gets its own chain of drafts in the **Agents** tab.

- Give every agent that runs at the same time its own name, for example `claude-roof` and
  `claude-hull`. Several agents can build different sub-builds of one model at once this way, and
  you accept each one's drafts separately.
- Sub-agents that work through the same MCP server share its name. That is fine: they go through
  one process.
- Never use `--user human`. It edits the model directly, with no draft to review.

### Builders in copies of one project

When nobody accepts drafts (an agent-only project), the whole model can live in one agent's
drafts. To give several builders their own copy of it:

1. Copy the project to a new file, for example `sqlite3 drama.sb ".backup grape.sb"`.
2. The builder opens the copy under its own name (`as: "claude-grape"`) and runs
   `project {action:"adopt", agent:"claude"}`. It takes over that agent's live drafts in the copy,
   with the parts it has seen and its selections, and builds on them. The original file is not
   touched.

An agent keeps to one project once it has proposed something there; until then it may open
another. A file deleted and copied again under the same name (with its `-wal` and `-shm`) is
opened afresh on the next call, so a retry needs neither a new name nor a server restart.

## 3. Install the design skill

[`skills/lego-design`](../skills/lego-design) teaches an agent to design original models: a written
brief, a 3D blockout, techniques, building clump by clump with renders, checking, and instructions.
It is a plain folder in the [Agent Skills](https://agentskills.io) format: `SKILL.md` with a name and
description, reference notes, and Python helpers (they need `numpy`, and `blockout.py` also
needs `Pillow`).

Claude Code and opencode both load skills from `~/.claude/skills`, so one copy serves both:

```sh
git clone https://github.com/levtechs/SuperBrick.git
mkdir -p ~/.claude/skills
cp -R SuperBrick/skills/lego-design ~/.claude/skills/
pip3 install numpy pillow
```

To keep the skill up to date with the repo, link it instead of copying:

```sh
ln -s "$PWD/SuperBrick/skills/lego-design" ~/.claude/skills/lego-design
```

To install it for one project only, put it in that project's `.claude/skills/` (Claude Code and
opencode) or `.opencode/skills/` (opencode). Install it in only one of these places, because two skills
with the same name can conflict.

Other harnesses: anything that reads Agent Skills can load the folder. If yours doesn't, tell the
agent to read `skills/lego-design/SKILL.md` before it starts designing.

Then ask, for example, *"Design a LEGO lighthouse on a rocky island, about 400 pieces, in
~/projects/lighthouse.sb"*, and open the project in SuperBrick to watch the drafts arrive.
