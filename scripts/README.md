# Two laptops, one project

Both laptops on the same private network (office Wi-Fi or a phone hotspot). There is no sign-in, so never expose the hub to the internet.

## Host laptop

```powershell
.\scripts\start-host.ps1            # picks a private IPv4 (192.168.* > 172.16-31.* > 10.*); -Ip to choose
```

It generates a bridge token unless `ONE_CENT_BRIDGE_TOKEN` is set, binds uvicorn to that one address (never `0.0.0.0`), and prints:

- `http://<ip>:8000/join` — the join page, with one "Open as" link per person
- `http://<ip>:8000/project?as=maya`, `?as=jonas`, `?as=clara`
- the exact bridge commands for Jonas (Claude Code) and Lena (Grok Build), token included

The token appears on `/join` only when that page is opened on the host machine itself; other laptops see "ask the host for the token".

If the other laptop cannot connect, allow Python through Windows Firewall for private networks.

## Developer laptop

```powershell
.\scripts\join-laptop.ps1 -Server http://<ip>:8000 -Token <token> -As jonas -Agent claude-code -Repo C:\path\to\clone
```

It checks for `python`, `git`, the agent CLI (`claude` or `grok`), that `-Repo` is a git clone and that the hub answers `/api/hub/state`, then runs `python -m bridge ...`.
