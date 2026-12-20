# Security policy

## Supported versions

Only the [latest release](https://github.com/eduVPetry/Dofus-Profits/releases) and the latest `main` are supported. Fixes go to the `main` branch and into the next release; older releases are not fixed.

## Reporting a vulnerability

**Please do not open a public issue for a vulnerability.** Report it privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability**. Only the maintainer sees the report.

Please include:

- what an attacker could do, and what they need first (a crafted file, a network position, access to your session…);
- the steps to reproduce it, and the release you ran or, from the source code, the commit (`git log --oneline -1`);
- your system and desktop (Windows; Linux with X11, KDE on Wayland or another Wayland desktop).

Never include your ntfy topic, your `config/local.yaml` or `config/state.yaml`, or a game capture you have not cropped.

Dofus Profits is maintained by one person in their spare time, so replies are best effort. Once a fix is merged, the report can be published, with credit if you want it.

## What counts as a vulnerability here

The program runs on your own computer, as your user. It reads and writes files in its data folder, downloads recipes, asks GitHub for the latest version's number (the packaged program), can send notifications through ntfy, and can send clicks and keys to the game. These are vulnerabilities:

- **Input sent outside the game.** Automated clicks and keys are only sent while the game has the focus, and the stop key (F8 by default), the mouse in the top-left corner, or the game losing the focus stops them. A way to make the program send input to another window, or keep sending it after one of those stops, is a vulnerability.
- **Leaking the ntfy topic.** Whoever knows it can read your notifications and send you false ones, so it is kept only in `config/local.yaml` and, when set in the window, `config/state.yaml`, both of which Git ignores; on Linux and macOS, the program makes `state.yaml` readable only by you. A way for it to end up in another file, a log, a notification or the repository is a vulnerability.
- **Leaking personal data.** That means the screen captures saved when `DOFUS_PROFITS_OCR_DEBUG` is set, which show the whole screen. A way for these to be sent anywhere, or committed by following the documented steps, is a vulnerability.
- **Files and downloads that do more than give data.** The configuration is read with a safe YAML loader, and data files and the API's answers are read as plain data. A crafted file or API answer that runs code, or writes outside the data folder, is a vulnerability.
- **Weaker connections.** The API, GitHub and the ntfy server are reached over HTTPS only; a `server` that does not start with `https://` is refused, and so is a redirect to an unencrypted address. A way to make any of them fall back to an unencrypted connection is a vulnerability.

## Out of scope

- **Anything that needs code already running as your user.** Such a program could do whatever Dofus Profits does. For example, any program on your D-Bus session could send the program false focus reports during automation on KDE, but it could also send input to the game itself.
- **The game's terms of service.** Automating the game client may break them (see the README); that is a risk of using the program, not a vulnerability in it.
- **The ntfy server.** Notifications pass through it, and the operator of `ntfy.sh` (or of your own server) can read them. They say how many prices were read, at the end of an update the most profitable items with their profit, and when a reading stops, the market and the reason (never an error's text, which may hold paths); nothing about you or your account.
- **Vulnerabilities in a dependency.** Report them to that project. If the version pinned in `constraints.txt` is affected, tell us here, and the pin will be updated.
