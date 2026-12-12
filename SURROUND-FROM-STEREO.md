# Surround from stereo: how the Smart method was tuned (0.66.2)

The **Smart** method makes a 5.1 or 7.1 version of an ordinary stereo track. It separates the track into vocals, backing vocals, drums, bass and the other instruments, then places each part around the room. This page records the work done to make the result more comfortable to listen to: what was wrong, what was tried, what was kept and what was dropped.

Most of it was judged **by ear** on real discs and a sound bar with surround speakers, with measurements used to find out why something sounded wrong.

## 1. Rear speakers overpowering the lead vocal

**What was heard:** on some tracks the instruments behind the listener were louder and harsher than the singer in front.

**Why:** the rear and side channels were levelled against the front pair by raw signal energy. The front pair carries most of the bass, which counts for a lot of energy but not much loudness. The rears are brighter, so at the "same" level they *sounded* louder. On the worst test tracks an instrumental passage put the rears far above the centre.

**Tried first, and dropped:**
- Turning down everything in the rear while the lead sang. The backing vocals then dipped whenever the lead came in, which sounded wrong: they need to carry on to the end of their phrase.
- Re-levelling every track by perceived loudness. It helped the bad tracks but also changed tracks that already sounded fine, by 4 to 6 dB.

**Kept:** the original levels stay as they were (rears about 6 dB and sides about 9 dB under the front pair), and a **guard** steps in only where it is needed:
- only **instruments** in the rear and side speakers are ever turned down, never the backing vocals and never the front;
- while the lead sings, the instruments behind may not rise too far above the voice, and the limit is stricter for a track whose rears are badly out of balance than for one that is nearly right;
- judged as heard (A-weighted), the instruments behind never sound much louder than the front pair;
- the start of each correction is soft, and no more than 12 dB is ever taken off.

A well balanced track changes by only about 1 dB. On one of the problem tracks, the rears' excess over the centre vocal fell from about 9 dB to 6 dB.

## 2. Instruments dipping and swelling

**What was heard:** notes in the rear speakers dipping for a moment, or not finishing naturally.

**Why:** the guard reacted within a tenth of a second to every change in the lead voice. Its overall limit was also worked out with the backing vocals included, so when they came in, the instruments were turned down.

**Fixed:** the guard now moves slowly (about 0.6 s down, 2.5 s back up), and judges the instruments on their own. **Neither group's level changes the other's.**

## 3. Robotic, echoing backing vocals

**What was heard:** backing vocals sounding thin, watery or electronic in places.

**Why:** the lead was separated from the backing with a frequency mask worked in long windows (about 93 ms), which smears the sound.

**How it was chosen:** short clips of the backing vocals alone were compared: the old method, shorter windows, no mask at all, and the unsplit vocals for reference.

**Kept:** no mask. The model's estimate of the lead is simply taken away from the vocals. The backing vocals sound much more natural. Because the lead in the front now comes from that estimate too, it is the part to listen to if anything sounds different.

## 4. A volume dip that was not in the file

On one track the whole sound dipped on one sound bar, at the moment the lead voice came back after an instrumental break.

The mix, the copy on the disc, the Dolby Atmos conversion and the audio actually sent to the TV were each measured, and all held their level. Short test clips showed that no group of speakers dipped on its own, and that the dip depended on how loud the sound bar was playing.

Two changes to hold up the rear speakers were tried and **removed again**, because they did not reliably cure it. The conclusion is that this is the sound bar's own behaviour, and the encoder was left alone.

## 5. Trying changes without rewriting a disc

A track's surround version can now be **re-made from its stereo file** (Spatial audio window). The new file is written beside the old one, which is removed only when the new one is safely there, and the stereo track is not touched.

## Good to know

- Surround versions made with earlier releases keep the old sound. Re-make them to get these changes.
- Separating a finished stereo mix is always an estimate. Some tracks will suit it better than others.
