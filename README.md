# MiniDisc Manager

A software utility for Windows and for Macs with Apple silicon, to manage Hi-MD and standard MiniDisc recorders over USB: see what is on a disc, add, move, split, combine, rename and delete tracks, group them, copy a disc, save tracks to the PC or to a Walkman, and play a disc on the PC, a Sonos speaker or a Google TV while the disc is read.

Version 0.80.1 (Windows and macOS) · Copyright (c) 2026 Vinny Powell · see `LICENSE.txt` and `THIRD-PARTY-NOTICES.txt`

## 0.80.1: much faster writing to standard discs

- Adding tracks to a standard MiniDisc was very slow on some computers: a user's 32 minutes of music took over two hours. The progress display was holding up the
  transfer. In their test the same tracks now write about three and a half times faster.
- **Mac:** the album look-up now names a standard disc *Artist - Album*, as on Windows.

## New in 0.80.0: re-encode a track, and a much quicker album look-up

- **Re-encode a single track:** click its format in the track list and choose another, made from the disc's audio or from your original file. The new track takes
  the old one's place and keeps its spatial audio. This is new, and it **deletes the old track** once the new one is checked (or first, if the disc has no room for
  both), so keep a copy of anything you cannot replace.
- **Spatial audio for LP2 tracks:** on a standard disc, *Add spatial audio* now takes LP2 tracks as well as SP, and can make them from your original files.
- **Quicker album art:** Deezer and iTunes are asked first, so it usually takes seconds. After a write there is a **Skip album art** button, and it gives up by itself.
- **Fixed:** surround from a standard disc reached the TV as stereo with an MZ-RH1.
- **Fixed:** renaming a track no longer makes its spatial audio be read from the disc again.

## New in 0.79.0: choose your sides, and Needledrop in five languages

- **Choose what to record and save (Windows):** untick the sides or tracks of an LP you do not want.
- **Stop side:** end a side without waiting for the run-out; Needledrop then waits for the next one.
- **Needledrop in French, German, Dutch and Spanish**, with spoken prompts. Opened with Rip LP it follows MiniDisc Manager’s language.
- **PC Link (experimental):** for a Sony MDS-PC3 with its PCLK-MN10 / MN10A box: play, rename and (Windows) record. Tried on one deck.
- **Surround speakers on this computer (experimental):** all 5.1 / 7.1 channels to an HDMI amp. Not yet tried on a real amp.
- Spoken prompts say “Number” for “No.” before a number.

## New in 0.78.0: better Rip LP, and fewer waits

- **Rip LP no longer stops a side early (Windows):** a long fade and a quiet opening are no longer taken for the run-out while the listing says there is more to come.
  The first track’s name is spoken too, and the whole record is called LP, 12", 10" or 7".
- **Surround is never dropped quietly (Windows):** if the surround copies cannot go on the disc, you are asked first.
- **No reseating before adding spatial audio:** after spatial audio has been erased from a standard disc, more can be added straight away. The read-back check is
  skipped that time, and the disc still needs taking out and putting back before spatial audio is played from it.
- **Skip the look-up:** lyrics and video searches can be skipped, and give up by themselves.
- **Group pictures:** tick a group and its picture shows in Disc Information.

## New in 0.77.0: stereo or surround at a press

- **Stereo | 5.1 / 7.1 switch** on the player bar and in the Pop Out window, for this PC and for a TV or soundbar. A track that is playing carries on in the other version.
- **Rip LP on a standard MiniDisc (Windows):** the surround copies made from your record can now go on the disc too. Before, only the stereo tracks were written.
- **Edit lyrics** from the Lyrics card or the Pop Out window, to put right wrong words or line times.
- **Fixed:** adding songs to a standard disc with spatial audio left its “Spatial data” tracks showing, and searched for lyrics and videos for them.
- **Fixed:** a slow online search after adding tracks no longer says the recorder may have stopped answering.

## New in 0.76.0: use two recorders at once

**Fixed:** in 0.75.0 on Windows, adding tracks could stay on “Finishing off”, and the group, disc name, art, links and lyrics were skipped. Please update.

- **A tab for each recorder (Windows):** write to one while you browse, play or add to the other. Press **Use both recorders at once**.
- **Either tab can cast** to your TV or speaker, and has its own Pop Out window.
- **You can see what each is doing:** a tab says *working* or *waiting for you*, and spoken prompts name the recorder and take turns.
- **Fixed:** choosing only some of a disc’s tracks to save to a Walkman; on the Mac, turning a Hi-MD disc back into a standard disc.
- **Lighter:** less processor use while nothing is playing.

Convert, split and combine, clone, disc packages, copying between recorders, CD, Rip LP and streaming recording are used with one view. Tried with an MZ-NH700 and an MZ-NH600.

## New in 0.75.0: genres, and a better Rip LP

**Fixed:** in 0.74.0 on Windows the Add window never opened, so tracks could not be added from the PC. If you have 0.74.0, please update.

- **Genres:** give a disc a genre in Disc Information and it shows as a badge whenever that disc is loaded. Pick from the list or add your own. On a Hi-MD disc each group can have its own, and genres are stored on the disc too.
- **Rip LP, on to the disc:** the sleeve becomes the group’s picture, and the album’s Discogs and Wikipedia links come across.
- **Save Tracks (MD):** write an LP to MiniDisc without keeping a copy in your music folder.
- **Better track splits:** a brief dip in a fade-out no longer hides the real gap, and the splits shown while a side records are marked as provisional.
- **Turning the record over** no longer starts the next side recording before the needle is down.
- **Zoom** into the waveform to place a split exactly, and sides are listed as Side A, B, C and so on.
- Many missing French, German, Dutch and Spanish texts have been added.

The Rip LP changes are in Needledrop, so they are for Windows. Genres are on Windows and Mac.

## New in 0.74.0: better Rip LP

- **No track times?** If the album look-up finds none, you are told, and you can type them in from the sleeve before recording, so the track breaks can still be predicted.
- **Clear out old recordings:** a new **Recordings** button lists every raw recording with its album and size. The ones you tick go to the Recycle Bin, so they can be restored. Saved tracks are not touched.
- A time scale under each recorded side, with a **Go to** box.

These are in Needledrop, so they are for Windows.

Needledrop is also available on its own, without MiniDisc Manager: https://github.com/vinnypowell/needledrop

## New in 0.73.0: Rip LP (vinyl to MiniDisc)

Press **Rip LP…** (Windows only) to record a vinyl record with Needledrop, which now comes with the program:

- The needle drop starts the recording and the run-out groove stops it; tracks are split for you and the album is looked up, by name or by a photo of the barcode.
- **Save Tracks (PC)** saves FLAC, WAV or MP3, with optional 5.1 / 7.1 copies. **Save Tracks (PC & MD)** also sends the album to MiniDisc Manager, with its disc name, cover and surround copies ready to write.
- The **Sony PS-HX500** (with the Sony Turntable Driver) is supported, including DSD. **Other USB turntables, and line or microphone inputs, are experimental**: I have none to test with. If yours misbehaves, please report its make and model and attach `%LOCALAPPDATA%\Needledrop\app.log`.

Also fixed: spoken prompts and progress wording no longer say surround is being created when the file already has it, and the spatial progress bar sparkles even with Windows animations off.

## New in 0.72.0: two recorders side by side, and Hi-MD discs back to standard

💿💿 **Two recorders, side by side**
Plug in two recorders and you see both discs next to each other. Drag a track from one to the other. Hi-MD to Hi-MD, standard to standard, and between the two, with your choice of recording mode (all the Hi-MD modes are there, from PCM down to 48 kbps). The recorder you have selected sits on the left.

🔊 **Surround travels with the track**
If a track has a spatial (surround) version, copying it now takes the surround with it: between standard discs, and both ways between Hi-MD and standard. On a standard disc the surround uses extra recording time (often more than the song itself), so if it will not fit the app tells you first and copies the song alone. Copying surround between Hi-MD and standard is brand new, so I would love to hear how you get on.

↩️ **Hi-MD back to standard MiniDisc**
Formatted a 60, 74 or 80 minute disc as Hi-MD and want it back? Choose Format, then Standard MiniDisc. The app walks you through it: you unplug and replug the USB cable, usually twice. It erases the disc. This works on the MZ-NH700. The MZ-NH600 and MZ-RH1 have not managed it on their own.

🔌 **No Zadig needed (Windows)**
If Windows has no driver for your recorder, press **Install driver** and answer the Windows prompt. In Hi-MD mode the recorder then no longer shows as a drive letter.

🗣️ **Shorter spoken messages**
The voice prompts get to the point, and a timer that could show silly times during surround writing is fixed. French users no longer see some Spanish wording.

**Good to know**
* Copying *from* a standard disc needs a recorder that can send audio back: an MZ-RH1, or an MZ-NH600 / NH700 / NH800 using the temporary patch.
* The 48 kbps mode uses a free online encoder, so it needs the internet and sends the audio there.
* The new features have been tried on Windows with an MZ-NH700 and MZ-NH600. They are in the Mac version but have not been tried on a Mac yet.

## New in 0.71.0: standard MiniDisc spatial audio, done properly

Version 0.70 put surround sound on standard (SP) MiniDiscs by storing **all of a disc's surround in one hidden track**. Using it showed the problem with that:

- **Deleting a song didn't free its surround.** A MiniDisc can't trim a track, so the deleted song's data stayed on the disc. Surround takes several times the room of the song itself.
- **Every addition rewrote everything.** The whole hidden track was read back, written again and checked, which took longer with every song.

### What's changed

- **Each song now has its own hidden track.** A song and its surround are one thing again.
- **Deleting a song removes its surround with it, in seconds.** (Removing one song on a disc with the old single track took us about 19 minutes; with the new layout it took 2 seconds.)
- **Adding a song writes only that song.** Nothing already on the disc is rewritten.
- **Discs made with 0.70 still play.** The first time you delete a song from one, the app splits the old track into separate ones. That takes several minutes, once.
- **Tidy spatial audio** clears data left by songs you deleted on the recorder itself.
- **The disc picture** shows each song together with its surround, as it does for Hi-MD.
- **Convert to Hi-MD now carries the surround across** instead of dropping it.
- Convert LP to SP is no longer suggested on a disc with surround, the time estimates are much closer, the "skip the check" box now does what it says, and a TV surround picture that could fail is fixed.

### Please note

- Spatial audio on standard discs is still **experimental**. It needs an MZ-RH1, or a Hi-MD recorder the download patch works on. Adding and deleting with the new layout were tested on an MZ-NH700 with Windows.
- **Not yet tried on a real disc:** splitting a 0.70 disc, Convert to Hi-MD with surround, and anything on a Mac. Keep copies of music you care about.
- **Leave the check on.** In testing it once caught a surround track that didn't read back correctly; the app erased it and a second attempt worked.
- After a surround track has been erased, unplug, take the disc out and put it back, then reconnect before playing.

## New in 0.70.1: more surround on a standard MiniDisc, and it starts sooner

- **Play as it arrives.** The first time you play a disc's surround it used to be read in full first. Now the first song starts in about a minute and a half and the rest arrive behind it (Windows).
- **Fit more music on a disc.** When you add songs with a surround version you can record the stereo song in **SP, LP2 or LP4**. **A lower stereo recording format doesn't affect your surround sound:** the 5.1 or 7.1 is made from your original file, at the quality you choose. It only changes the stereo version a normal recorder plays. Older decks without MDLP play LP2 and LP4 songs as silence.
- **It tells you if it'll fit** before it starts, and on a nearly full disc it can make room for the surround. It keeps a copy on your computer until the new one has been checked.
- **See where the space went:** the surround has its own block on the disc picture and its size under Disc usage, and Time left shows how much more music fits in 5.1 or 7.1.

## New in 0.70.0: surround sound on a standard MiniDisc

**An ordinary SP MiniDisc can now carry 5.1 and 7.1 versions of its songs.** A standard disc has no file system, so the surround is stored in one extra LP2 track whose frames tell the ATRAC3 decoder "nothing to play here". A recorder or deck plays that track as silence. MiniDisc Manager hides it, reads it back, and plays the songs in surround: on headphones, as Dolby Atmos on a Google TV, or on a Sonos soundbar.

- **One step:** *Add tracks from PC and create a Spatial 5.1 / 7.1 version...* now works with a standard disc. The songs go on in SP as normal and still play on any deck.
- **Or use songs already on the disc:** *Recording > Add spatial audio*.
- **How much fits:** on an 80-minute disc, roughly 27 minutes of music with 7.1 at High quality, or a 40-minute album with 5.1 at Medium.
- **You need** a recorder that can send audio back to the computer: an MZ-RH1, or a Hi-MD recorder that the download patch works on.
- **This is experimental.** It has been tested on an MZ-NH700 with the Windows version, and not yet on a Mac. Try it on a disc you don't mind about first, and please say how you get on.

Also new: a **Sonos soundbar** (Arc, Beam) now gets spatial tracks as surround, from Hi-MD discs too, and cancelling a surround build answers much sooner.

## 0.69.1: manual update

The user manual now covers **Add spatial audio to this disc**, the step-by-step window for Convert to Hi-MD, and the battery reminder when the recorder has to be restarted. No other changes.

## 0.69.0: add spatial audio to a disc that already has tracks

A new **Add spatial audio to this disc** tab in the Recording card gives tracks that are already on a Hi-MD disc a Spatial 5.1 or 7.1 version, made from the disc's own audio and stored beside the track. It has the same step-by-step window and spoken steps as an Add, and a "How it works" page (also in French, German, Dutch and Spanish). It is a pseudo surround version, estimated from the stereo sound.

- The Opus quality choices show their bit rates, and the pictures show five dots for a 5.1 job and seven for 7.1.
- On a standard disc the spatial buttons are greyed out, with a note saying why.
- Convert to Hi-MD uses the step-by-step window, its Cancel no longer hangs on recorders that use the temporary patch, and every "unplug and replug the recorder" message (Convert, Clone, Disc copy) now says to take the battery out and put it back if there is one.
- The voice says 7", 10" and 12" as "7 inch", "10 inch" and "12 inch". The disc lookup on MusicBrainz retries and tries IPv4 first.

## 0.68.2: spatial audio on MP3 tracks

On a Hi-MD disc with several MP3 tracks, each track now shows its own spatial version. Before, the spatial audio could show on the wrong track, and replacing one could remove another. Discs already written this way are read correctly; nothing needs writing again.

## 0.68.1: for testing a Sony CMT-C7NT fix

This version is for testing a fix for the Sony CMT-C7NT staying on "Reading the recorder". It has not been tried on that model yet.

- The Sony CMT systems (C7NT, L7HD, M333NT / M373NT, SE7, AH10) are no longer asked for their firmware version.
- If loading a disc fails, the screen now shows the error and the driver guide button instead of staying on "Reading the recorder".

## New in 0.68.0: bass in Supernova, and better pop-out lyrics

**Supernova**

- **The bass has its own channel**, in orange at the back of the stage: a beam, a pillar of light and sparks, with a glow on the floor and stronger rings.
- Speakers are named in full (Front Left, Side Right and so on), and the stage sways more slowly.

**Lyrics in the Pop Out window**

- Long lines are **no longer cut off** when they light up.
- The text **grows and shrinks** with the window.
- The lit line **follows the Visualiser's colour** (rainbow, fire, ice and the others).
- **Drag the divider** to make the lyrics wider or narrower; double-click it for the usual width.

## New in 0.67.0: Supernova

A new way to *see* surround sound, for tracks with a spatial version. Choose **Supernova** in the Visualiser list:

- You sit at the heart of a star. A beam of light and sparks bursts out to **every speaker**, as far as that speaker is loud.
- Each speaker stands as a pillar of light, the bass sends rings across the floor, and the height speakers of a 7.1.4 mix are raised above the stage.
- **Pop Out** gives it a window of its own. (A Google TV keeps its own drawn displays.)

## New in 0.66.2: surround from stereo sounds more balanced

Work on the Smart surround method, tuned by ear:

- Instruments in the rear speakers **no longer overpower the lead vocal**. They are turned down gently, and only when they would cover the voice.
- **Cleaner backing vocals:** they are split from the lead in a different way, with much less of a robotic, echoing sound.
- The full story, including what was tried and dropped: **[how the surround sound was tuned](SURROUND-FROM-STEREO.md)**.

Also:

- **Re-make a track's surround version** from its stereo file, without rewriting the track.
- Casting to a TV with a Sonos soundbar, the **volume slider can drive the soundbar directly** and answers at once (see Settings).
- **Lyrics and YouTube videos** are looked up after writing to a disc (both can be switched off).
- PC Cleanup has **Tick all**; long track names no longer cut off the progress figures.

## New in 0.66.1: hear which track is being worked on

- The spoken prompts **name the track** being read, written, split, copied or looked up, and say "Track 2 of 5" when there are several.
- A new animated picture while the lead and backing vocals are separated.
- The progress window's columns are headed **5.1 Build** or **7.1 Build**, and **Stereo**.
- **Fixed on the Mac:** the natural voices are now used. Versions 0.63.0 to 0.66.0 spoke with the Mac's own voice by mistake.

## New in 0.66.0: backing vocals behind you

**The Smart surround method now tells the lead singer from the backing singers.**

- Where there are clear **backing vocals**, they come from the **rear and side speakers**, with the lead in front.
- The lead reaches a rear speaker only as a **clean** copy of an emphasised word. The old echo is gone.
- Where there are no obvious backing vocals, the surround stays much as before.
- Everything runs on your own computer, using the Karaoke 2 model of [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui) (by Anjok07, aufr33 and the UVR developers), built into the program.
- It takes longer: about **two or three minutes a track**.
- Surround versions already on a disc do not change. Add the track again for the new one.
- Also fixed: "Do not ask again" on the saved-copy question after casting is now respected.

## New in 0.65.0: see your disc being written

### A new disc writing window

Adding tracks and ripping a CD now show clearly what is happening, from start to finish.

- **Overall progress** at the top: a progress ring, the time left and the time it should finish.
- **Every step**, marked waiting, in progress or done, each with its own time.
- **Every track**, ticked off at each stage.
- **Animated pictures** that show what is being done: making the surround version, encoding, writing to the disc or checking it.
- **Pause and Cancel** while the surround versions are being made (and while a CD is read), up to the moment writing starts.
- **A summary at the end** in place of a block of text: what was added, how long it took, and anything to check.

The times are estimates, and get closer as the program learns how fast your computer and recorder are.

### Higher-quality files are encoded for you

Files such as **24-bit / 96 kHz** (and mono or other sample rates) can be added as they are: they are converted and encoded for the disc automatically. Before this release, such WAV files were refused on standard discs. Your files are not changed.

### More intuitive voice prompts

- Each prompt **names the track** and says what is being done to it.
- Prompts are said when things happen, and give the same time left as the window.
- The album art and Wikipedia / Discogs look-ups are announced.
- In French, German, Dutch and Spanish, a title that is plainly English is said by an English voice.

### Fixed

- The time left could show hours while writing, after surround versions had been made.
- Splitting a long file in the Add window lost the spatial 5.1 / 7.1 option.

## New in 0.64.0: simpler, fuller spoken prompts

- **Three levels:** Off, Problems only and Everything (the default). Settings you made earlier carry over.
- **Everything says as much as possible, for every operation:** the start, each step, each item as it starts in full ("Reading track 2 of 5."), the time left in any long stage every 2 minutes, questions, the end and problems. Clone and Write from a package are announced step by step too.
- **Spatial versions explain themselves:** making the stereo version, analysing the music, splitting it into vocals, drums, bass and the other instruments, placing the parts around the room, building the surround file, encoding the spatial version.
- **A truer window title:** the Add window says "Preparing the spatial audio" (and that nothing has been written yet) while the spatial versions are made on the computer, and "Writing to the disc" only once the real write begins.
- **Deleting a track also removes its spatial version** from a Hi-MD disc, so nothing is left behind. The TIDY button is still there for leftovers from earlier deletes, and tells you if the automatic removal ever fails.

## New in 0.63.0: natural voices, and faster file checking

- **The spoken prompts now sound natural.** Eleven free, offline neural voices are built into the program, in English, French, German, Dutch and Spanish, so the prompts no longer sound like the old robotic system voices. Nothing is downloaded and nothing is sent anywhere. English: Jenny (the default), Alba and Northern English; French: Siwis; German: Thorsten (and an expressive one); Dutch: Pim, Ronnie and Nathalie; Spanish: Davefx and Sharvard.
- **Pick one in Settings:** Spoken prompts > Voice offers the voices for the program's language and shows who recorded the chosen one and under which licence. The system voice stays as a fallback, so a prompt is never lost.
- **Adding tracks is much faster to check.** "Checking the files" no longer reads and decodes every whole file just to find its length, so a long album on a network drive is checked in seconds instead of minutes.
- The program is larger because the voices are included (about 860 MB for Windows, about 910 MB for the Mac). Credits and licences are in `LICENSES/voices.txt` and `THIRD-PARTY-NOTICES.txt`.

## New in 0.62.0: an optional patch for older NetMD recorders

- **MZ-N710 and MZ-NF810:** many people asked for these older portable recorders to send tracks back to the PC, as the Hi-MD recorders can. It is now a Settings switch, **off to begin with**, with a warning window you must tick before it turns on. The author has not been able to try it on these recorders, so use a spare disc and fresh batteries.
- **Locked down:** only USB ID 054C:00C8 with firmware S1.x is ever patched, and the patch lives in the recorder's memory only (nothing is written to the disc or the recorder's permanent memory; unplugging the recorder clears it).
- **Check this recorder:** a new button on the Recorder card (for these portables and the full-size decks MDS-JB980, MDS-JE780 and MDS-NT1) reads which firmware the recorder reports and whether the patch library covers it. It loads no patch and writes nothing, and gives a text you can copy and send so support can be added.
- The warning and the check are translated into French, German, Dutch and Spanish.

## New in 0.61.0: spoken prompts

- **The program can tell you what it is doing.** Your computer's own voice announces the stages of a job, when it finishes, questions and problems.
- **You decide how much:** off, finished and problems only, include stages (the usual choice) or every track, with your choice of voice, volume and which cards speak. They are on to begin with, and only problems are said while music plays.
- **Lyrics:** making lyrics by listening now names each track, and the Lyrics window tells you when found lyrics still need saving to the disc.
- **Fixed:** a crash of the ATRAC3plus encoder on an unusual track is now retried at a very slightly lower level.

## New in 0.60.0

- **Surround from a CD:** Rip a CD can now **Make a surround version**, giving every ripped track a pseudo Spatial 5.1 or 7.1 copy as well as the stereo track (Hi-MD discs).
- **Move whole groups:** drag a group by its heading, up or down the track list, and all its tracks go with it.
- **Album art colours:** the disc picture takes the colours of your album art, for tracks and group bands.
- Group bands are shown again on discs with spatial files, and the *How it works* help is updated in all five languages.

## How surround from stereo works

A stereo recording has two channels; the voice and the instruments are already mixed together in them. To make a surround version, the **Smart** method works through these steps, all **on your own computer** (nothing is uploaded, and no internet is needed):

**1. It analyses the track.** It measures, moment by moment, where a simple surround upmix of the same recording would put sound behind you. That gives it a guide to when the music opens out and when it draws in.

**2. It splits the sound into its audio components.** An AI model, [Spleeter](https://github.com/deezer/spleeter) by Deezer (MIT licence, built into the program), listens to the recording and estimates which parts of the sound belong to:

- the **voice** (then divided into **lead** and **backing** vocals, see below)
- the **piano**
- the **drums**
- the **bass**
- **everything else** (guitars, strings, synths and so on)

The model was trained by Deezer on recordings where those parts were available separately, and has learnt what each tends to sound like. Played together, the five parts add back up to the original recording.

A second model, Karaoke 2 from [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui) (by Anjok07, aufr33 and the UVR developers), then divides the voice into the **lead** singer and the **backing** singers.

**3. It places the parts around the room.** The model only separates; where things go is decided by the program's own rules:

| Part | Where it mostly goes |
|---|---|
| Lead voice | The centre speaker, with a little in front left and right |
| Backing vocals | Behind and to the sides, where there are clear ones |
| The voice's width and echo | To the sides and behind |
| Drums | In front |
| Bass | In front, with the low notes also in the subwoofer channel (kept light) |
| Piano | Mostly to the sides, with some in front and behind |
| Everything else | Shared between front and surround, moving further back as the music builds |

Now and then an emphasised word also comes from one of the rear speakers: a clean copy, with no echo.

**4. It keeps the loudness true to the original.** The surround version gets louder and quieter as your stereo recording does, and the peaks are kept 2 dB below full level.

**5. It stores the result on the disc**, beside the track, as a Spatial 5.1 or 7.1 copy. The recorder still plays your original stereo, and your files on the computer are not changed. It takes about two or three minutes a track.

**What to expect**

- It is **an estimate made from stereo, not a real surround mix**. A studio engineer works from the original multitrack tapes; this works from the finished two channels.
- The separation is **not perfect**: a little of one instrument can come through with another. Instruments such as guitar and strings are not separated individually.
- Results **vary from song to song**, so trust your ears.
- Files that are **already 5.1 or 7.1 are not processed** this way: their own surround mix is used.

The **Standard** method skips the splitting. It is a quicker surround upmix with the rear level measured and set for each track.

## New in 0.58.1

**Fixed:** adding a real surround file (5.1, 7.1 or larger) to a Hi-MD disc stayed on *Checking the files…* in 0.58.0. **New:** Sony **.oma** files that are not copy-protected can be added; ATRAC3 and ATRAC3plus are copied to a Hi-MD disc unchanged (files made by SonicStage are usually protected, and are refused). The Google TV choice, Settings, tooltips and Help now say **5.1 / 7.1** where 7.1 applies. If you have 0.58.0, please update.

## New in 0.58.0: surround sound from any stereo track

**Turn a stereo track into a Spatial 5.1 or 7.1 recording, on your own computer, while you add it to the disc.** Press **Add tracks from PC and create a Spatial 5.1 / 7.1 version…**, pick your stereo files, choose 5.1 or 7.1 and press Add. The recorder keeps playing the original stereo; the surround version is stored on the Hi-MD disc beside it as an ordinary spatial (HMSA) copy.

- **Smart** (the default) *listens to each track first*. An AI separation model (Deezer's Spleeter, built into the program and run on your own computer: no download, no account, no internet) splits the track into its **audio components: voice, piano, drums, bass and everything else**. The parts are then placed around the room: the **lead vocal in the centre**, the voice's width and the band **behind you**, the **piano mostly at the sides**, **rear speakers that take over as the music builds**, **backing vocals behind you**, an emphasised word now and then in a rear speaker, a light bass channel, and **loudness that follows the original**. The placement was tuned by comparing it with a real commercial 5.1 mix.
- **Standard** is fast: a surround upmix with the rear level measured and set for each track.
- The result is a full spatial track: it plays in **headphone surround** on the computer, **casts to a Google TV** (a 7.1 version as **Dolby Atmos**), and can be saved as **FLAC 5.1 / 7.1** or **Dolby Digital Plus 5.1**.
- It is an estimate made from stereo, not a real surround recording, and says so wherever it appears.

Also new: the **waveform strip** under the Visualiser now also shows while you cast, and follows the TV's position; small **icons** in front of every source button in the Recording card; a shorter message while spatial copies are written; Wikipedia look-ups at a gentler pace.

## What it does

- Reads and edits Hi-MD discs (PCM, ATRAC3 LP2/LP4, ATRAC3plus, MP3) and NetMD / standard MiniDisc discs.
- Adds tracks from files, audio CDs, Bandcamp, SoundCloud, internet radio, podcasts, audiobooks, Yoto cards and a Sony Walkman (or another audio player that shows up as a drive), and copies a disc to such a player.
- **0.66.0:** Smart surround separates **lead and backing vocals**: backing vocals come from behind, and the lead sent to the rear is clean, with no echo. About two or three minutes a track.
- **0.65.0:** **A new disc writing window** (progress, time left, every step and track, Pause and Cancel before writing starts, a summary at the end); higher-quality files such as 24-bit / 96 kHz are encoded for you on standard discs too; more intuitive voice prompts.
- **0.64.0:** **Simpler, fuller spoken prompts** (Off, Problems only, Everything; every operation announced step by step, each item in full, time left every 2 minutes); the Add window says "Preparing the spatial audio" until the real write begins; deleting a track also removes its spatial version.
- **0.63.0:** **Natural voices** for the spoken prompts (eleven free offline voices in five languages, built in; credits in Settings); adding tracks is checked in seconds instead of minutes on a network drive.
- **0.62.0:** **Optional patch for older NetMD recorders** (MZ-N710, MZ-NF810): a Settings switch, off to begin with, with a warning you must tick; untried by the author. **Check this recorder** on the Recorder card reads which firmware a recorder reports (also for the MDS-JB980 / JE780 / NT1 decks) without patching or writing anything.
- **0.61.0:** **Spoken prompts**: the computer says what the program is doing (Settings can turn them down or off); making lyrics by listening names each track; the Lyrics window says when lyrics still need saving to the disc; an ATRAC3plus encoder crash on an unusual track is now retried.
- **0.60.1:** HMSA (Hi-MD Spatial Audio) is now credited as a file format devised for MiniDisc Manager, in the licence, the spatial audio guide, Help and the manual. No other changes.
- **0.60.0:** Rip a CD can **make a surround version** (pseudo Spatial 5.1 / 7.1) of every track; **drag a group by its heading** to move it with all its tracks; the disc picture takes its **colours from the album art**; group bands are back on discs with spatial files; help and translations updated.
- **0.59.0:** Smart surround now uses **Deezer's Spleeter** model (MIT licence), built in and run on your own computer. It also picks out the **piano**, which is placed mostly at the sides, and it is **much quicker**. The surround version now gets louder and quieter **as the stereo original does**, with 2 dB of headroom, so loud passages no longer sound harsher. The downloads are smaller.
- **0.58.1:** **Fixed:** adding a real surround file (5.1, 7.1 or larger) to a Hi-MD disc stayed on *Checking the files…* in 0.58.0. **New:** Sony **.oma** files that are not copy-protected can be added; ATRAC3 and ATRAC3plus are copied to a Hi-MD disc unchanged (files made by SonicStage are usually protected, and are refused). The Google TV choice, Settings, tooltips and Help now say **5.1 / 7.1** where 7.1 applies.
- **0.58.0:** new: **surround sound from any stereo track**: **Add tracks from PC and create a Spatial 5.1 / 7.1 version…** creates a Spatial 5.1 or 7.1 copy of each stereo file as it is added to a Hi-MD disc. **Smart** separates the voice, drums, bass and the rest with an AI model that runs on your computer (built in, no download, no internet) and places them around the room, with rear speakers that take over as the music builds, short echoes of emphasised words in a rear speaker, a light bass channel and steady loudness; **Standard** is a fast upmix with an automatic rear level. It plays in headphone surround, casts to a Google TV (7.1 as Dolby Atmos) and saves as FLAC or Dolby Digital Plus. An estimate made from stereo, not a real surround recording. Also: the waveform strip while casting, icons in the Recording card, a shorter spatial-write message, gentler Wikipedia look-ups.
- **0.57.0:** new: a **narrow waveform under the Visualiser** (and under the display in the pop-out window) while a track plays on the computer: the shape of the track in the Visualiser's colours, the part already played bright, a white line for where it is now, and a click anywhere on it jumps there; it starts to fill in while the track is still being read from the disc. **Surround channels display:** with Peak marks ticked the dB figures show the held peak (they rise at once, stay for two seconds, then fall slowly) instead of flickering; the channel names and figures are drawn sharper, and the pop-out no longer stretches its picture by a pixel or two. **Wikipedia look-ups** now go at one request every 2.5 seconds and, when Wikipedia asks for a pause, wait and try again by themselves. **Listen** (lyrics made by listening) gives up on a track that the disc stops sending for two minutes and goes on with the next one; two stalls in a row stop it with a note.
- **0.56.0:** new: **Discogs links for single tracks**, for discs that mix artists: **Track links…** in the Discogs tab of Disc Extras (and **Discogs: this track** in a track's own window) finds the Discogs page of the ticked tracks one after the other, from the artist and title; an album's own link is never replaced by a track's. On a Hi-MD disc they are stored on the disc beside the album links, and disc packages and clones carry them. **Disc usage** now lists the Wikipedia links and the Discogs links on the disc as separate items. Fixed: about 100 texts (Google TV, spatial audio, channel volumes, Settings and help) were shown in Spanish to French users and in English to Spanish users; every language now has its own, and Spanish now matches French, German and Dutch.
- **0.55.0:** new: **Discogs links**: each album also gets a Discogs link, shown under the Wikipedia link in Disc Information and opening in the same small window. Discogs no longer lets programs search without an account, so the best matching album page is found through MusicBrainz (which lists the Discogs page of most albums); when it has none, the link is a Discogs search for the album. A new **Discogs** tab in Disc Extras lists the links, with Find all, Paste, Change and Remove; on a Hi-MD disc they are stored on the disc beside the Wikipedia links, and the backup includes them. **Discogs account…** lets you paste your own Discogs access token (kept on your computer only) so albums are searched on Discogs itself, which also brings back the Discogs part of *Search by hand*. A new setting switches the automatic Wikipedia and Discogs look-ups on or off (looking one up sends the album and artist name to Wikipedia and MusicBrainz).
- **0.54.0:** new: **Wikipedia links**: each album gets a link, shown under the album art, and songs can have one too; articles open in a small window, in the program's language when Wikipedia has them, otherwise in English; on a Hi-MD disc the links are stored on the disc as well as on the computer (looking one up sends the album or song name and the artist to Wikipedia). Tracks added to a Hi-MD disc now carry the **date added**; the backup includes the Wikipedia links; **Find YouTube videos** shows a progress bar and closes itself when finished.
- **0.53.0:** new: **drop a whole album folder** onto the window; **click a track on the disc picture** for its details and waveform; **colour the disc picture by track or by format**; **Disc usage** and **Time left** as tidy lists covering every recording mode and spatial copies; **PC Cleanup** (top bar) shows everything the program keeps on your computer, with Keep and Remove; long video extractions show real progress; the Mac version is no longer labelled beta.
- **0.52.0:** new on macOS: **two recorders**, as on Windows since 0.51.0: with two connected only the one you select is read and written, and **Recording → Recorder to recorder** copies ticked tracks from the disc in one to the end of the disc in the other. Windows and macOS: the temporary firmware patch that lets an MZ-NH600 / NH700 / NH800 send a standard disc's audio back is now used by itself wherever it is needed, with nothing to tick (switch it off in Settings if you do not want it). Fix: the headings and tabs of the Disc Management, Disc Conversion and Disc Extras cards (seen squeezed on a Mac).
- **0.51.0:** new (Windows): **two recorders**. With two connected, only the one you select is read and written, and **Recording → Recorder to recorder** copies ticked tracks from the disc in one to the end of the disc in the other (Hi-MD exactly as stored, spatial files included; standard disc to standard disc, where SP is encoded again). Also: a plain message when a recorder has no WinUSB driver; and on Windows and macOS, Stop ends the read of the next spatial track, files left on a disc that was emptied on the recorder can be removed, and the MZ-NH600 is listed once and can use the experimental download. The extra logging of 0.50.6 is off again.
- **0.50.6:** full-size NetMD decks (Sony MDS-JB980, JE780, NT1): the program no longer waits without end for an answer the deck does not give (not yet confirmed on a deck); that version also wrote a detailed log to help find faults; and the **3D Prints** menu now has eight files, adding HMSA Opus 7.1 rack lettering.
- **0.50.5:** looking up track names for a video file now also works for editions with a different number of tracks: the chapter lengths are matched to the track lengths of the closest releases, chapters with no match are left blank, and a list of releases lets you choose one by hand.
- **0.50.4:** audio from a video file: adding one MKV or M2TS file now opens a window to choose its audio stream, cut it at its chapters into tracks and look up the track names, then adds them (a surround stream keeps its spatial copy on a Hi-MD disc); and a fix for the Sony full-size NetMD decks (MDS-JB980, JE780, NT1), which hand back the previous command's answer.
- **0.50.3:** a stuck ATRAC3+ encode no longer stops a write: after about 25 seconds the encoder is restarted on a slightly quieter copy of that track; and the track change of a surround album on a Google TV no longer pauses and restarts the next track.
- **0.50.2:** J-Card printing no longer trims the album art: the slim-case front and the disc sticker show the whole picture, scaled to fit.
- **0.50.1:** fix for the full-size NetMD decks (Sony MDS-JB980, MDS-JE780, MDS-NT1): they answer the recorder status questions in a different layout, which stopped the app with "Format and input mismatch"; the app now carries on and reads the disc. While the status is unknown it cannot show whether the deck is playing.
- **0.50.0:** saved copies for casting: what is read from the disc for a Google TV or Sonos room is kept on the PC so the next play starts quickly (on by default), with a question when you stop a cast, a reminder at start (can be switched off) and a Delete all saved copies button in Settings.
- **0.49.3:** the skip-read-back setting is translated (French, German, Dutch, Spanish), the manual describes it, and the album art search names the disc after the album it found.
- **0.49.2:** fix: the artist and album of a track are now filled in and kept correctly. New: a setting (and a tick box in the Add window's Spatial audio box) to skip reading spatial files back to check them after writing, to save time (off by default). New: the album art search now also names the disc after the album it found.
- **0.49.1:** fix: a Google TV that is slow to answer no longer makes a 7.1 or 5.1 album wait for every track to be read first; **Stop** now cancels an album that is still being prepared; the TV subtitle and start-up note say Dolby Atmos for 7.1 tracks. New: the **Pop Out window stays in front** of other windows (a Settings switch, on by default).
- **0.49.0:** new: **channel volumes**. A Channels button in the player bar (and a Channels panel in the Pop Out window, under the volume) sets the volume of each channel of a spatial (HMSA) track from -12 to +6 dB, with the full channel names. It is used for the headphone mix on the PC and for the 5.1 or Dolby Atmos sound sent to a Google TV, and is remembered for each disc. A change never restarts the playing track: the new volumes are used from the next track. Fix: pressing Next on a Google TV that plays an album stream (for example a 7.1 Dolby Atmos disc) restarted the same track; the app now checks that the TV moved and loads the stream again at the right place when it did not.
- **0.48.1:** new: **edit the lyrics** of a track (change the words or the time of a line, or delete a line); removing lyrics now sticks, on the disc too, and **Save lyrics to the disc** works after a removal; timed lyrics whose lines come in fast bursts are marked as **timing doubtful**. New: **Spatial audio…** replaces the spatial version of a track on a Hi-MD disc (for example with a higher Opus quality) or adds one, writing the new file before removing the old one. Fix: the Disc Information ring marks short tracks that have a spatial version; same on the Mac (beta).
- **0.48.0:** new: **7.1 and 7.1.4 tracks play on a Google TV as Dolby Atmos**, automatically (no setting). A track with a 7.1 or 7.1.4 spatial version is mixed to a 5.1 core and sent with Dolby Atmos side information, so the TV or soundbar rebuilds the separate side, back (and ceiling) channels. It is an approximation, but on a Google TV with a Sonos Arc Ultra it sounded clearly more spatial than plain 5.1; it works for single tracks, gapless albums and the lyric screens, and the TV gets plain 5.1 if the Atmos sound cannot be made. Also: the **Codec** column of the track list now shows the format's name with its bit rate (for example ATRAC3+ Hi-SP 256 kbps) and the separate kbps column is gone; fix: a gapless album on a Google TV could stop at the change from one track to the next; same on the Mac (beta).
- **0.47.1:** fix: on the **commercially pressed MiniDisc** case in Disc J-Cards, the front cover now shows the whole album picture (it was cropped) with the title and artist below it, and the track lists on the booklet page and the rear tray card are spaced out to use the full height; same on the Mac (beta).
- **0.47.0:** new: **Disc J-Cards** has a **Case** choice. "Commercially pressed MiniDisc" draws the paper parts for the larger case that pre-recorded MiniDiscs came in: a front cover (72.9 × 104.9 mm) or a folded 4-page booklet (145.8 × 104.9 mm, the cover plus a page with the track list) and the rear tray card (106 × 101.5 mm: 12 mm spine, 82 mm back, 12 mm spine, with fold marks), printed at real size with crop marks (no bleed is added). New: a **Stop** button in the Pop Out window; a Rescan that has to wait for a disc read now says so. French, German, Dutch and Spanish texts are included; same on the Mac (beta).
- **0.46.0:** new: a Settings choice, **Delay for the lyrics on a Google TV** (0 to 5 seconds). Some TVs and soundbars play the sound a moment after the picture, so the lyrics on the TV run early; set the delay once for your TV and it applies to every lyric screen on the TV (stereo, 5.1 surround and gapless albums). The Pop Out lyrics timing, kept for each disc, then only has to cover the small differences between discs. Fix: loading a different disc now stops what was playing from the old disc, so the player bar and the Pop Out button no longer carry over.
- **0.45.0:** new: the Pop Out **Lyrics timing** is now remembered for each disc, quietly in the background (every disc needs its own). It also reaches the lyric screens on a Google TV; on gapless playback a timing change does not alter the track that is playing or the rest of the album already on its way to the TV, it takes effect from the next track or album you start.
- **0.44.0:** new: a **3D Prints** button in the top bar, between Help and Cards. It opens a window with six ready-to-print 3MF files, for a 20-disc or a 10-disc MiniDisc rack (no lettering, the HMSA Opus 5.1 lettering, or the MiniDisc logo and name), each with a preview picture and a Save button; the lettering is a separate part for a second colour. Also in 0.43.1: the lyrics column of the Pop Out window no longer shows a scroll bar.
- **0.43.0:** new: **gapless albums on a Google TV**: while 5.1 surround plays, the tracks that follow are joined into one continuous stream, so the sound runs from one track into the next with no pause (before, the TV stopped for several seconds between tracks). The TV starts after the first track and the other tracks are read from the disc and added while it plays; the tracks stay separate in the list and each shows its own lyrics. Two new Settings: "Play an album straight through on a Google TV, with no pause between tracks" and "Start the album on a Google TV after the first track". New: **Sonos rooms are told which track comes next**, so they move on by themselves the moment a track ends. The Pop Out **lyrics timing** control now goes to ±5 seconds (it stopped at 1.5; Shift-click moves in steps of 0.25 s), because the best setting for a Google TV can be well over a second. French, German, Dutch and Spanish texts are included.
- **0.42.0:** new: a smaller sticker size in **Disc Stickers**, "J-card disc sticker (7:12, 35 × 60 mm)", the same shape as the Disc J-Cards sticker (now 35 mm wide by default); it can be sent to the HP Sprocket and the Polaroid Hi-Print, centred at its true size on the 2 × 3 inch paper, with a tick box for a thin cut line around the 35 × 60 mm area. New: a disc with HMSA spatial audio tracks (for example HMSA Opus 5.1) can show an **HMSA badge** on its stickers and J-cards. With the track list switched off, the album name and artist are set larger to fill the sticker. French, German, Dutch and Spanish texts are included.
- **0.41.2:** new: **lyrics on a Google TV during 5.1 surround**: a spatial track that plays as 5.1 surround on a TV now shows its cover, title, artist, album and the timed lyrics (the line being sung lit) on the TV, with the same 5.1 sound, instead of a still picture (a track without timed lyrics keeps the still picture). Switch it in Settings or with the Lyrics button in the player bar. New: **Font on the TV lyric screens** (Settings), nine typefaces for the stereo lyric video and the 5.1 screen. The Pop Out window now has a TV lyrics tick box, a TV font list and a Lyrics timing control. Fix: a long track title no longer runs over the album line on the TV. French, German, Dutch and Spanish texts are included.
- **0.41.1:** fix: when an album plays on from one track to the next, the lyrics of the new track no longer jump ahead to the last lines while the track is still being read from the disc.
- **0.41.0:** fix: the lyrics in the Pop Out window now keep time with the music even when the main window is behind it or minimised. The player bar at the bottom no longer clips its right-hand buttons (Play on, Repeat, EQ, Surround, room, volume) in a narrow window: they drop to a second row.
- **0.40.0:** new: **Pop Out Playing Disc Information**: once a track is playing, a button at the top opens the Visualiser, the Track time display, the cover, the play / previous / next buttons, the seek bar, a volume slider and the lyrics in a window of their own (on another screen if you like), and the main window takes the space back. Fix: Disc Stickers and Disc J-Cards now use the album picture kept on the PC for a standard disc. French, German, Dutch and Spanish texts are included.
- **0.39.0:** new: **Add tracks from Walkman (Audio Player)** and **Save tracks to Walkman (Audio Player)**: for a Sony Walkman, or another audio player that shows up as a drive when plugged in (or any folder you choose). Add its music to the disc through the usual Add to disc window, or copy the whole disc or just the ticked tracks to the player as FLAC, MP3 or WAV in a new Artist / Album folder. The heading says whether the whole disc or only some tracks are copied, every track has a tick box, and the artist and album folder names are worked out from the tracks and the disc title and can be changed. Existing files on the player are never changed. French, German, Dutch and Spanish texts are included. Tried with a Sony NW-A30 on Windows; the Mac version (beta) is new there and has not yet been tried with a real player.
- **0.38.0:** new: **Add tracks from Podcasts** and **Add tracks from Audiobooks** (free public-domain books from LibriVox, found through the Internet Archive): browse by genre or subject, or search by name, subject or episode title; episodes show their length; no album art lookup for them. Add to disc shows an encoding time estimate for the ATRAC3+ formats and a warning for files over 30 minutes on a standard disc. The Visualiser card is hidden unless a track is playing. Fix: some Spanish texts appeared in the French language.
- **0.37.0:** new: **ATRAC3+ 48 kbps** recording option for Hi-MD discs, mainly for podcasts and audio books (speech): about 0.36 MB a minute, roughly 45 hours on an empty 1 GB disc. Unlike the other formats it is encoded by the free online ATRAC encoder at atrac.minidisc.wiki, so the audio of those tracks is sent over the internet to that service (nothing else is; every other option stays on your PC); long tracks are sent in ten-minute pieces, and if the service cannot be reached the program says so and suggests Hi-LP 64 kbps. Music at 48 kbps sounds thin. Also fixed: a saved card height can no longer leave a large empty gap above the Tracks list.
- **0.36.1:** new: **Update now** in the new-version notice (installed Windows copy): the program downloads the new Setup, checks it against the published checksum, closes, installs it and starts again by itself; it will not start while a disc operation is running.
- **0.36.0:** new: new-version notice. Once a day the program asks this project's GitHub release page which version is the newest and shows a small box (Open download page, Later, Skip this version) if yours is older. Nothing about you is sent and nothing is installed by itself; switch it off in Settings, or use Help > Check for updates.
- **0.35.2:** fix: the bass (LFE) meter in the Surround channels display now moves; it is judged against its own loud level instead of the full-range channels.
- **0.35.1:** fix: the program now starts even when the numpy library cannot be loaded on a computer (for example a missing Microsoft Visual C++ runtime); only the Surround channels display, binaural playback and the TV picture styles are switched off then.
- **0.35.0:** new **Disc J-Cards** tab (Recording box): makes the J-card for the slim MiniDisc case (11 mm tab, 5.5 mm spine, 68 mm front, with an optional 66 mm fold-out panel for the track list) and a disc sticker, to print on any printer (Print, a PDF with crop and fold marks, or PNG pictures). On a Hi-MD disc the printable page can be stored as `JCARD.PDF` and opened again from an **Open J-Card** button in Disc Information. The Disc labelling tab is now called **Disc Stickers** (unchanged otherwise). French, German, Dutch and Spanish texts included. Same version number on the Mac (beta). There is no Intel Mac version of 0.35.0: the experimental Intel image stays at 0.34.5 and is no longer updated.
- **0.34.5:** the Windows and Mac versions now share one version number. Windows has no other changes. On the Mac (beta): adding a spatial audio track with the Opus (smaller) setting now works (the error "Unrecognized option 'vbr'" is fixed), and copying a whole disc to the Mac (Disc Package, Clone, cut and join) no longer fails on a disc with more than 5 tracks. The Intel Mac image has both fixes too.
- **0.34.0:** the disc is now named "Album: Artist" when you name it as you add tracks or rip a CD; Rip a CD has Tick all and Untick all buttons; a Hi-MD recorder's name ends with "(Hi-MD disc)"; smaller layout and Clone fixes. **New: a macOS version (beta, Apple silicon)** with the same version number: Hi-MD and standard discs, CD ripping, playing discs (also 5.1 to a Google TV), Convert, recording from Bandcamp and SoundCloud and internet radio, and lyrics, including the "Listen" recogniser. See the macOS section below.
- **0.33.5:** Clearer "How it works" help for Disc Package, Clone, Remove, Disc labelling, Groups and the Recording entries (Rip CD, Yoto, Internet Radio), as short step-by-step lists in all five languages.
- **0.33.4:** Find YouTube videos now searches every track when none is ticked, and its window closes by itself when the search is finished.
- **0.33.3:** the Sony NetMD decks MDS-JB980, MDS-JE780 and MDS-NT1 now show their own details and picture. They share one USB ID, so when the program cannot tell which is connected it asks, and remembers the answer.
- **0.33.2:** many more of the pop-ups, progress lines and messages are translated (French, German, Dutch, Spanish); folded cards, open tabs and the zoom are remembered with the card layout; adding SP tracks to a standard disc shows the expected time and notes that LP2 / LP4 send faster; the Surround channels display reads its spatial file only when it is chosen; the volume slider for a Google TV is smoother.
- **0.33.1:** the visualiser and the Surround channels display now work while playing to a Sonos room, and the card layout (places, sizes, hidden cards) is remembered between runs, with a switch in Settings.
- **Disc packages (0.33.0):** save a whole disc as one `.mdpack` file and let someone else write a copy of it with their own copy of the program: the audio exactly as stored, the names, groups, disc name, picture, sticker label, group pictures, lyrics and YouTube links. **Disc Extras > Disc Package > Export disc package...** asks where to save it first; **Import package...** checks every file and then writes it to a blank disc of the same kind, with a byte-for-byte check on a Hi-MD disc. The write now shows overall progress, a step list and a time estimate. There is also a **Help** menu (user manual and read me) and a Settings switch for the optional firmware patch on MZ-NH700-type recorders. Everything new is translated into French, German, Dutch and Spanish.
- **Surround channels display (0.32.0):** for a track that has a spatial version, three new visualiser styles show the live level of every channel in dB with peak marks: speaker circles laid out like the room, vertical bars, or horizontal bars, with a see-through Sound centre ring that follows where the sound is coming from. It also works while a 5.1 track plays on a Google TV.
- **Split a long file before adding it (0.31.3):** a whole album ripped as one long file (a DVD-Audio or vinyl rip, 5.1 and 7.1 included) can be cut into its tracks on the PC before it is added, from a pasted list of lengths or start times or from the file's own chapter marks, rather than written to the disc as one long track and split afterwards. Each cut is moved to the quietest moment nearby, each surround piece keeps its own spatial version, and the disc is written once.
- Name the disc as you add: the Add window has Artist, Album and Disc name boxes that apply to every added track.
- Splits, combines, moves, fades and renames tracks, with groups, auto split, album look-up and timed lyrics.
- Clones a disc, saves tracks to the PC, burns an audio CD, keeps a track list on the disc.
- Converts a standard (SP / LP) disc to Hi-MD, and rewrites LP2 / LP4 tracks as SP (spreading them over two discs when they do not fit) so that players without LP support can play them.
- Prints disc labels (HP Sprocket and Polaroid Hi-Print over Bluetooth, or as a picture).
- Plays the disc on the PC, a Sonos room or a Google TV, with a choice of level-meter and spectrum displays.
- **Spatial audio:** keeps the surround version of a track on a Hi-MD disc next to its normal stereo track; Clone and Split carry it across (0.31.0); splitting a long track is explained step by step (0.31.2). See below.

## What is in this repository

`needledrop/` holds the source of Needledrop, the LP recorder behind **Rip LP** (build it with `needledrop\build.bat` before building the installer).

The source of the program.

| Path | Purpose |
|---|---|
| `himd_app.py` and the other `.py` files | the application, USB access to Hi-MD and NetMD recorders, disc editing, lyrics, album look-up, recording from online sources, playing to Sonos and Google TV |
| `ui/` | the window (one HTML page) and the recorder pictures |
| `helper/` | the Node helper scripts that read and write the disc, an audio helper and a CD-burn script |
| `ps/` | small PowerShell scripts (Bluetooth, sound outputs) |
| `macos/` | the Mac version: the same program adapted for macOS, with its background service and install scripts (see its own README) |
| `installer/` | the build script and Inno Setup file that make the installer and portable zip |
| `LICENSES/`, `LICENSE.txt`, `THIRD-PARTY-NOTICES.txt` | licences |
| `README.txt` | the full user guide |
| `experimental/` | work in progress, not used by the program |

**Not included:** the bundled runtime (Python, Node.js with the MiniDisc libraries, ffmpeg), which is large. The installer and portable zip on the Releases page contain everything and need nothing else installed. To run from source you need Windows, Python 3.12 with the packages in `LICENSES/python`, and the runtime folder from a release (copy its `runtime` folder next to `himd_app.py`).

## Spatial audio (HMSA)

HMSA™ (Hi-MD Spatial Audio) is a spatial audio file format devised by Vinny Powell for MiniDisc Manager. © 2026 Vinny Powell. It carries audio encoded with Opus or WavPack, which belong to their respective authors. Hi-MD is a trademark of Sony; this format is not affiliated with or endorsed by Sony.

A Hi-MD disc can keep the **surround version of a track** next to its normal stereo track. The recorder plays the stereo track like any other; the surround version is a hidden file on the disc in a small format called **HMSA** (Hi-MD Spatial Audio: ordinary Opus or WavPack audio in a wrapper that keeps every channel). Only this program can read it.

- **Add** a real 5.1, 7.1 or larger surround file (WAV, FLAC, MKA, AC-3 and similar) and tick *Also keep the spatial version on the disc*. Choose Compact (Opus) or Lossless (WavPack).
- **Add** a real 5.1, 7.1 or larger surround file (WAV, FLAC, MKA, AC-3 and similar) and tick *Also keep the spatial version on the disc*. Choose Compact (Opus) or Lossless (WavPack). **Spatial audio…** later replaces a track's spatial version (for example with a higher Opus quality) or adds one to a track that has none.
- **Listen on the PC** in headphone surround, or on a **Google TV with a soundbar** as 5.1 surround (Dolby Digital Plus). A 7.1 or 7.1.4 track is sent automatically as **Dolby Atmos**: the 5.1 sound plus side information the program makes itself, so the soundbar rebuilds the side, back and ceiling channels (an approximation, not the original Atmos mix). Albums play gapless, and the TV shows the cover, title and the **timed lyrics** while the surround sound plays (switch it off in Settings or with the Lyrics button).
- **Channel volumes:** a **Channels** button (also in the Pop Out window) sets each channel from -12 to +6 dB, for the headphone mix and for the sound sent to the TV. It is remembered for each disc and applies from the next track.
- **Clone and Split** carry the spatial versions across: Clone copies them to the new disc, and Split cuts them at the same places so each part gets its own. A progress bar shows each spatial file being written and checked.
- **Save spatial version…** writes the surround as FLAC 5.1 / 7.1, Dolby Digital Plus 5.1 or every channel as stored, for any home-cinema player.
- It can also **make a surround version from an ordinary stereo track** (an estimate, and labelled as one). It does not decode Dolby Atmos objects (an Atmos file is used as its plain 5.1 / 7.1 channels), and does not remove copy protection.

Read the full guide, including exactly what was and was not tested: **[SPATIAL-AUDIO.md](SPATIAL-AUDIO.md)** (also `SPATIAL-AUDIO.txt` in the download).

## Download

See the Releases page for the Windows installer, the portable zip and the Mac disk image (`MiniDisc-Manager-0.64.0-mac-arm64.dmg`). The highly experimental Intel Mac disk image stays at 0.34.5 (release `v_0_34_5`) and is no longer updated.

## macOS

A Mac with Apple silicon (M1 or newer) and macOS 13 or newer. Download the `.dmg` from the Releases page, drag the app to Applications and read **READ ME FIRST** in the disk image. The app is not signed by Apple, so the first time you open it you use System Settings > Privacy & Security > Open Anyway; it then offers to install a small background service (macOS only lets a service talk to a recorder), which asks for your Mac password once. It has been tried on one recorder (a Sony MZ-NH700) and one Mac. Yoto, Save to disc, Bluetooth printing and speakers are not in the Mac version, and Burn Audio CD is experimental: see [`macos/mac/RELEASE-NOTES.txt`](macos/mac/RELEASE-NOTES.txt). The source is in [`macos/`](macos/).

**Intel Macs (highly experimental, no longer updated):** the last separate disk image for Macs with an Intel chip is `MiniDisc-Manager-0.34.5-experimental-mac-x86_64.dmg` on the 0.34.5 release; there is no Intel version of 0.35.0. It was only built and checked by running its programs under Rosetta on an Apple silicon Mac: it has never been run on a real Intel Mac or with a recorder, and no further development of it is planned. Use it at your own risk, and never on a disc you cannot replace. The Apple silicon version above is the supported one.

## Languages and installation help

The program can be used in **English, French (Français), German (Deutsch), Dutch (Nederlands) and Spanish (Español)**: use the Language button with the flag at the top of the window. The translations are drafts, and corrections are welcome (please open an issue).

Installation and USB driver setup, in your language:

- **USB driver guide:** `DRIVER-SETUP.html` comes with the download and opens in your browser in English, French, German, Dutch or Spanish (flag buttons at the top of the page). The program opens it in the language you have chosen.
- **Portable zip, first steps:** [Français](installer/LISEZ-MOI.txt) · [Deutsch](installer/LIES-MICH.txt) · [Nederlands](installer/LEES-MIJ.txt) · [Español](installer/LEEME.txt) · [English](installer/portable-readme.txt). They cover unzipping (and the Windows "Unblock" step), the first start, driver setup, backups and requirements.

The full user guide (`README.txt`) is English only.

## Warning

MiniDisc Manager can write to and erase MiniDiscs. It has been tried mainly on the Sony MZ-NH700, MZ-NH600 and MZ-RH1, and other users have tested it with the Sony MDS-JB980 deck. Copy any recordings you cannot replace to your PC before editing a disc. Use it at your own risk. Close any other recorder software first: only one program can use the recorder at a time.

## Licence

The Python program and the window are under the MIT licence; the helper scripts in `helper/` that load the GPL-2.0 libraries are under GPL-2.0. `LICENSE.txt` says which is which, and `THIRD-PARTY-NOTICES.txt` lists the libraries the program uses.

Dolby, Dolby Audio, Dolby Digital Plus and Dolby Atmos are trademarks of Dolby Laboratories. Not affiliated with, authorised or endorsed by Sony, Sonos, Google or Dolby. Product and company names belong to their owners.

**Building from this source:** the natural voices (`tts/piper` and `tts/voices`) are not in this repository because of their size; the installers contain them, and `natural_voice.py` falls back to the system voice when they are absent.
