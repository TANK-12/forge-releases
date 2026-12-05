# Forge downloads

![Forge](https://openzenith.app/assets/hub-home.webp)

## What Forge is

Forge is a free program that puts lots of small, useful apps in one window on your own computer: files, notes and office work, PDFs, music and video, creative tools, games, readers and study helpers.

It all runs on your computer, not on a website. There is no account to make, nothing you do is uploaded, and most apps keep working with the internet off.

Apps that use AI run it on your computer too, so your words stay with you; the few that use cloud AI say so.

Download it once for Windows or Linux. Forge updates itself only when you ask, and one click undoes an update you don't like.

Website: https://openzenith.app/

Issues: [report a problem here](https://github.com/TANK-12/forge-releases/issues/new) (say your Forge version and system).

This repository holds only built files: the installers (release v0.4.10) and the update packs Forge downloads (the rolling 'Update packs' releases, with a list signed by the owner's key). The download page is https://tank-12.github.io/forge-releases/.

## Windows 10 and 11

- [Forge-Web-Setup-0.4.10.exe](https://github.com/TANK-12/forge-releases/releases/download/v0.4.10/Forge-Web-Setup-0.4.10.exe) (3 MB): Small setup: downloads only the apps you pick
- [Forge-Setup-0.4.10.exe](https://github.com/TANK-12/forge-releases/releases/download/v0.4.10/Forge-Setup-0.4.10.exe) (204 MB): Full setup: everything in one file, installs offline

## Linux (x64)

- [Forge-0.4.10-x86_64.AppImage](https://github.com/TANK-12/forge-releases/releases/download/v0.4.10/Forge-0.4.10-x86_64.AppImage) (266 MB): Double-click to install: Forge goes into your apps menu, with the AI tools ticked
- [forge-get-0.4.10-linux-x64.sh](https://github.com/TANK-12/forge-releases/releases/download/v0.4.10/forge-get-0.4.10-linux-x64.sh) (12 kB): Small installer script: downloads only the apps you pick
- [forge-0.4.10-linux-x64.tar.gz](https://github.com/TANK-12/forge-releases/releases/download/v0.4.10/forge-0.4.10-linux-x64.tar.gz) (281 MB): Full download: unpack, then run ./Forge/forge --install

## macOS 13 or newer

Apple silicon needs macOS 13 or newer; Intel needs macOS 14 or newer. The Mac downloads are checked on GitHub Mac machines (macOS 15 and 26, Apple silicon and Intel): installing, every app starting, and a new version keeping settings and saves. The first-open fix awaits confirmation on the affected Mac. macOS 13 and 14 have not been checked, and they are not signed by Apple.

Install with Homebrew (if a downloaded Forge.app is already in Applications, quit Forge and move that Forge.app out first):

```sh
brew install --cask tank-12/forge/forge
```

- [forge-0.4.12-macos-arm64.tar.gz](https://github.com/TANK-12/forge-releases/releases/download/v0.4.12/forge-0.4.12-macos-arm64.tar.gz) (308 MB): For Apple silicon Macs (M1 and newer): unpack, then drag Forge.app into Applications
- [forge-0.4.12-macos-x64.tar.gz](https://github.com/TANK-12/forge-releases/releases/download/v0.4.12/forge-0.4.12-macos-x64.tar.gz) (289 MB): For Intel Macs: unpack, then drag Forge.app into Applications

## Android 8.0 or newer

- [forge.apk](https://github.com/TANK-12/forge-android/releases/latest/download/forge.apk): Open Forge Home, Apps, Relay chat, Wallpaper, Computers, music widgets and the audio visualiser on your Android phone or tablet, or use the phone's own browser over home Wi-Fi or Tailscale. Phones · Forge for Android v0.24 APK or mobile browser The signed APK comes from GitHub Releases; Android asks once to allow installs from your browser, and installing a newer APK over an existing copy keeps your local settings. In the app, pair with the address and code Devices shows: it trusts only your computer's certificate and keeps no password.

## Phones

Or skip the app and use the phone's browser. On the computer, open Devices, Phones and switch on Phone link; then open the address it shows in the phone's browser, type the pairing code and add the page to the home screen. The phone and the computer must be on the same Wi-Fi.
## Installing on Linux

Linux: double-click the .AppImage (if nothing happens, right-click it, Properties, and allow it to run as a program). It asks once, with the AI tools Claude Code, Codex and Gemini ticked, then installs Forge in your home folder and apps menu and opens it. No password is needed. Or paste this one line in a terminal, which does the same. For Forge alone, without the AI tools, add `-s -- --no-ai-tools` after `sh`.

```sh
curl -fsSL https://openzenith.app/install.sh | sh
```

A system without curl (a new Ubuntu or Mint):

```sh
wget -qO- https://openzenith.app/install.sh | sh
```


## Updates

Forge looks for updates only when you press Look for updates in Settings, Updates; it never looks at the update list by itself. From there (or right-click an app) it updates one app or all of Forge: it shows what will change before anything does, downloads only what changed and puts the old files back if anything fails. It keeps the last few versions, so Go back undoes an update in one click. Your settings and saves are kept apart from the program and are never touched by an update. With Homebrew, update with brew upgrade --cask tank-12/forge/forge. A Mac does not update Forge by itself: otherwise download the new version from this page and replace Forge.app in Applications. Your settings and saves are kept apart from the app, in your Library folder, and stay as they are.

If an app turns out to be unsafe or broken, the signed update list can mark it withdrawn. The next time you check for updates, Forge stops that app, takes out its program files and tells you why. Your own files and saves in it are never touched, and a Forge that never checks for updates is never changed.
