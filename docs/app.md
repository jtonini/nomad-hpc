# The App, and Windows

## The app

```bash
nomad app
```

opens NØMAÐ's start page in your browser, on this computer only:

- **Try the demo** makes the demo (`~/nomad-demo`, made afresh each time)
  and starts its Console: made-up people to sign in as, one click each. See
  [Quick Start](quickstart.md) for who they are.
- **Set up my lab** starts `nomad init --web` and opens its pages in a tab
  of their own ([Your Own Lab](own-lab.md)). On Windows the page says how
  to do it on one of the lab's Linux machines instead (below).
- **My Console** opens this account's own Console, when it has one.

Keep its tab open while you use NØMAÐ. Once it is closed, NØMAÐ stops by
itself within ten minutes, and the demo with it; **Stop NØMAÐ** stops both
at once. Starting it again while it runs opens the same page.

Like the setup, the page answers only to this computer's own address and to
its key, which reaches the browser through a file only your account can
read: no one else on the computer can use it.

### Its icon

```bash
nomad shortcut
```

puts NØMAÐ's icon where you open programs from:

| System | Where |
|---|---|
| Windows | the Start menu, and the desktop |
| macOS | `~/Applications/NØMAÐ.app` |
| Linux | the menu of applications |

The icon opens the start page, with no terminal window. `nomad shortcut`
again replaces it (after an upgrade, say); `nomad shortcut --remove` takes it
away.

## On Windows

Windows needs no extra shell: PowerShell, which comes with it, is enough.
On Windows, NØMAÐ runs the demo and its Console, and the app; a lab's
monitoring runs on Linux.

### Installing

Either way takes a few minutes, and nothing needs an administrator.

**With uv** (it installs Python too). In PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close PowerShell and open it again, so that it finds `uv`, then:

```powershell
uv tool install "nomad-hpc[console]"
nomad shortcut
```

If PowerShell doesn't know `nomad`, run `uv tool update-shell`, then open
PowerShell again.

**With Python from python.org.** Install Python 3.10 or later from
[python.org](https://www.python.org/downloads/windows/), ticking **Add
python.exe to PATH**. Then, in PowerShell:

```powershell
py -m pip install "nomad-hpc[console]"
py -m nomad shortcut
```

Then open **NØMAÐ** from the Start menu or the desktop.

### Setting up a lab from Windows

The lab's machines are watched from Linux, so its setup runs on one of
them; you answer its questions in the browser on your Windows computer:

1. On the lab machine (at its desktop, or through ssh), run
   `nomad init --web`. It prints a link.
2. On your Windows computer, in PowerShell (Windows has ssh), bring that
   machine's page to yours, with your account and its name:

    ```powershell
    ssh -N -L 8000:localhost:8000 you@labmachine
    ```

3. Open the link it printed, in your browser.

Or use WSL, the Linux that comes with Windows: in it, NØMAÐ is set up as on
any Linux machine.

### What isn't on Windows

Admin > Shell (a terminal on the cluster's machines, in the browser) needs a
Unix, and says it isn't available on Windows. Everything a Console shows
from a cluster is the same in any browser, Windows' included.
