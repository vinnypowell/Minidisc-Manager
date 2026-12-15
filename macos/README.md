# MiniDisc Manager for macOS

Version 0.69.1 · for Macs with Apple silicon (M1 or newer), macOS 13 or newer.

**New in 0.69.0:** **Add spatial audio to this disc** (a Spatial 5.1 or 7.1 version of tracks already on a Hi-MD disc, with the step-by-step window, spoken steps and a How it works page), Opus quality choices that show their bit rates, spatial buttons greyed out with a note on standard discs, Convert to Hi-MD with the step-by-step window and a Cancel that no longer hangs, a battery reminder in the replug messages, and 7", 10" and 12" spoken as inches.

**Also in 0.64.0:** **simpler, fuller spoken prompts** (Off, Problems only, Everything; every operation announced step by step, each item in full, the time left every 2 minutes, each step of making a spatial version), the Add window says "Preparing the spatial audio" until the real write begins, and deleting a track also removes its spatial version.

**Also in 0.63.0:** **natural voices** for the spoken prompts (eleven free offline voices in English, French, German, Dutch and Spanish, built in; pick one in Settings, where its credit is shown), and adding tracks is checked in seconds instead of minutes on a network drive. The app is larger because the voices are included.

**Also in 0.62.0:** an **optional patch for older NetMD recorders** (MZ-N710, MZ-NF810), a Settings switch that is off to begin with and shows a warning you must tick (the author has not been able to try it on these recorders); and **Check this recorder** on the Recorder card, which reads which firmware a recorder reports (also the MDS-JB980 / JE780 / NT1 decks) without patching or writing anything.

**Also in 0.61.0:** **spoken prompts** (the computer says what the program is doing; Settings can turn them down or off); making lyrics by listening names each track; the Lyrics window says when lyrics still need saving; an ATRAC3plus encoder crash on an unusual track is now retried.

**New in 0.60.1:** HMSA (Hi-MD Spatial Audio) is now credited as a file format devised for MiniDisc Manager, in the licence, the spatial audio guide, Help and the manual. No other changes.

**New in 0.60.0:** Rip a CD can **make a surround version** (pseudo Spatial 5.1 / 7.1) of every track; **drag a group by its heading** to move it with all its tracks; the disc picture takes its **colours from the album art**; group bands are back on discs with spatial files; help and translations updated.

**New in 0.59.0:** Smart surround now uses **Deezer's Spleeter** model (MIT licence), built in and run on your own computer. It also picks out the **piano**, which is placed mostly at the sides, and it is **much quicker**. The surround version now gets louder and quieter **as the stereo original does**, with 2 dB of headroom, so loud passages no longer sound harsher. The downloads are smaller.

**Surround from stereo:** [how it analyses a track, splits it into its parts and places them](../README.md#how-surround-from-stereo-works).

**New in 0.58.1:** fixed: adding a real surround file (5.1, 7.1 or larger) to a Hi-MD disc stayed on *Checking the files…* in 0.58.0. new: Sony **.oma** files that are not copy-protected can be added; ATRAC3 and ATRAC3plus are copied to a Hi-MD disc unchanged (files made by SonicStage are usually protected, and are refused). The Google TV choice, Settings, tooltips and Help now say **5.1 / 7.1** where 7.1 applies.

**New in 0.58.0:** **surround sound from any stereo track**: **Add tracks from PC and create a Spatial 5.1 / 7.1 version…** creates a Spatial 5.1 or 7.1 copy of each stereo file as it is added to a Hi-MD disc. **Smart** separates the voice, drums, bass and the rest with an AI model that runs on your Mac (built in, no download, no internet) and places them around the room; **Standard** is a fast upmix. An estimate made from stereo, not a real surround recording. Also the waveform strip while casting and icons in the Recording card.

**New in 0.55.0:** **Discogs links**: each album also gets a Discogs link under the Wikipedia link, opening in the same small window; found through MusicBrainz (the best matching album page, or a Discogs search when there is none). A new **Discogs** tab in Disc Extras lists them, with Find all, Paste, Change and Remove; stored on a Hi-MD disc beside the Wikipedia links and included in the backup. **Discogs account…** lets you paste your own Discogs access token (kept on this Mac only) so albums are searched on Discogs itself. A new setting switches the automatic Wikipedia and Discogs look-ups on or off.

**New in 0.54.0:** **Wikipedia links**: each album gets a link, shown under the album art, and songs can have one too; articles open in a small window, in the program's language when Wikipedia has them, otherwise in English; on a Hi-MD disc the links are stored on the disc as well as on the computer (looking one up sends the album or song name and the artist to Wikipedia). Tracks added to a Hi-MD disc now carry the **date added**; the backup includes the Wikipedia links; **Find YouTube videos** shows a progress bar and closes itself when finished.

**New in 0.53.0:** **drop a whole album folder** onto the window; **click a track on the disc picture** for its details and waveform; **colour the disc picture by track or by format**; **Disc usage** and **Time left** as tidy lists covering every recording mode and spatial copies; **PC Cleanup** (top bar) shows everything the program keeps on your computer, with Keep and Remove; long video extractions show real progress; the Mac version is no longer labelled beta.

**Two recorders** (0.52.0): choose one at the top right; only that one is read and written. Copying between two Hi-MD discs has been tried on a Mac; between two standard discs it has had little or no testing there.

This folder is the Mac version of MiniDisc Manager: the same program as the Windows version in the main folder, adapted for macOS.
The download is the `.dmg` on the Releases page (`MiniDisc-Manager-0.64.0-mac-arm64.dmg`).

## What is different on the Mac

- **A background service.** macOS does not let ordinary programs talk to a recorder over USB, so a small service (`helper/mac_daemon.js`, installed with `mac/mac_install.sh`)
  holds the recorder and runs the disc commands for the app. The app asks for your Mac password once to install it. The service only runs a short list of
  checked commands, and a mount guard (`mac/native/mdm_mountguard.c`) keeps macOS from mounting the recorder's disc, because macOS would write to it.
- **Audio CDs** are read through macOS (`cdrip_mac.py`), **sound from streaming-site windows** is recorded with ScreenCaptureKit (`helper/appaudio_mac.swift`),
  and the optional lyric recogniser is whisper.cpp built for Apple silicon (`mac/build_whisper.sh`).
- **Not in the Mac version:** Yoto, Save to disc, the Bluetooth speaker chooser and Bluetooth label printing. Burn Audio CD is experimental. See
  [`mac/RELEASE-NOTES.txt`](mac/RELEASE-NOTES.txt) for what works, what is experimental and the known quirks.

## Installing

Open the `.dmg` and read **READ ME FIRST** ([`mac/DMG-READ-ME.txt`](mac/DMG-READ-ME.txt)). In short: drag the app to Applications; because the app is not
signed by Apple, open it once through System Settings > Privacy & Security > Open Anyway; press "Set up" when it offers to install the background service;
plug in the recorder and wait about a minute. `Uninstall MiniDisc Manager.command` in the disk image removes everything.

## Tested on

One Mac mini (M1, macOS 26) with one recorder, a Sony MZ-NH700, and a handful of Hi-MD and standard discs. Copy anything you cannot replace to your Mac before editing a disc.

## Intel Macs (highly experimental)

The 0.34.5 release carries `MiniDisc-Manager-0.34.5-experimental-mac-x86_64.dmg`, the program built for Intel Macs. There is no Intel version of 0.35.0 and it is no longer updated. It was built on an Apple silicon Mac and only its programs were run there, under Rosetta (ffmpeg, the ATRAC3+ encoder, Node and the USB module, checked); it has never been run on a real Intel Mac or with a recorder, so the recorder hand-over and the mount guard are untried on Intel. Its speech recogniser (for "Listen" lyrics) is built without the GPU and without the fast CPU instructions, so it is slower, and ffmpeg is built without the Intel assembly optimisations. No further development of it is planned. `mac/x64/build_x64_tools.sh` rewrites the build recipes in `mac/` to build the Intel tools under Rosetta.

## Building from source

The recipes for the tools that come with the app are in `mac/`: `build_ffmpeg_full.sh` (ffmpeg with MP3, https and text filters), `build_atracdenc.sh` (the ATRAC3+ encoder, with its small
patch), `build_whisper.sh` and `build_usb_module.sh`. Their licences and sources are listed in `THIRD-PARTY-NOTICES.txt` (section C-Mac). To run from source you need Python 3.9 or newer with
`pywebview`, `pyusb`, `libusb-package`, `numpy`, `pillow` and the `pyobjc` frameworks, plus the Node runtime and tools those scripts produce.

The licence is the same as for the Windows version: see `LICENSE.txt` and `THIRD-PARTY-NOTICES.txt`.
