# Play page: functional spec and user flows

**Status:** describes the Play page as it is on 2026-12-26, with the changes decided
since ([Decisions](#decisions)), which are not built yet.
**Scope:** what a person can do on the page, what the page must do in answer, and the
flows between. How it is built is left out; that is in
[How the Hub works](internals.md) and the [back-end functional spec](backend-functional-spec.md).
Where the page does not meet these requirements today, [Known gaps](#known-gaps) says so.

## 1. Purpose and users

The Play page lets a person practise the piano part of a duet while a bottle xylophone
plays the other part. It is the site's home page and needs no account.

| User | Situation | What they need |
|---|---|---|
| **Visitor** | A phone or computer, no hardware | Play at once, with the piano and the bottles on screen |
| **Pianist with a rig** | Opened the page from their piano board or bottle rig | Practise on the real piano, with the real bottles, or both |
| **Listener** | Wants to hear a duet, not play it | The virtual pianist plays the piano part |
| **Watcher** | Follows a practice running elsewhere on the site | See and hear it, with no controls |

### Terms

| Term | Meaning |
|---|---|
| **Duet** | A song with a piano part for the pianist and a part for the bottles |
| **Practice** | One playing of a song, from Start until it ends |
| **Site song** | A song the site offers to everyone |
| **Added song** | A song made from a person's file or description, kept in their browser only |
| **Linked** | A piano board or bottle rig is linked when the page was opened from it |

## 2. Main flow

```mermaid
flowchart TD
    open([Open the page]) --> ready{Rig and songs<br/>available?}
    ready -- no --> norig[Says why; Start is off]
    ready -- yes --> song[1 Song<br/>choose, load or compose]
    song --> who[2 Who plays<br/>piano and bottles]
    who --> level[3 Difficulty]
    level --> how[4 Practice<br/>mode and tempo]
    how --> preview[Score shows the song as it will be played]
    preview --> change{Change<br/>anything?}
    change -- yes --> song
    change -- no --> start[Start]
    start --> accepted{Can it play?}
    accepted -- no --> why[Says why; choices are free again]
    why --> change
    accepted -- yes --> play[Count-in, then the duet plays;<br/>notes are graded as they are played]
    play -- song ends --> result[How it went]
    play -- Stop --> stopped[Stopped, no result]
    result --> change
    stopped --> change
```

Every step has a default, so the shortest path is: open the page, press **Start**, play
the lit keys.

| Choice | Default | On a later visit |
|---|---|---|
| Song | The easiest site song | The song last chosen |
| Piano | Real if a piano board or a rig's microphone is linked, else On screen | Default again |
| Bottles | Bottle rig if linked, else On screen | Default again |
| Difficulty | Melody | Melody |
| Mode | Wait; Play along if the pianist cannot be heard | Default again |
| Tempo | 100% | 100% |
| Keys shown | Fit | As last chosen |
| Next key | Off | As last chosen |
| Computer keys | Shown where there is a mouse, else hidden | As last chosen |

## 3. User flows

### Flow A: first practice, on screen

1. The visitor opens the page. The Song card is open on the easiest song; its score shows.
2. They press **Start**. The page scrolls to the stage and says it is connecting, then playing.
3. One bar of count-in runs.
4. In Wait mode the music stops at the first piano note. The page names the key
   ("Waiting for E5") and the key pulses.
5. They press the key by touch, mouse or computer keyboard. It sounds, shows its grade,
   and the music goes on.
6. Steps 4 and 5 repeat until the song ends. The page says **Done** and shows **How it went**.

**Other paths**
- *Wrong key:* it sounds, and the music keeps waiting.
- *Stop pressed:* the practice ends with "Stopped." and no result. Notes already graded stay marked on the score.
- *Start pressed again:* a new practice, showing nothing of the last.

### Flow B: practise on a real piano or bottle rig

```mermaid
flowchart TD
    a([Opens the page from the board's own page]) --> b[The linked instruments are chosen;<br/>the page checks each one answers]
    b --> c{Found?}
    c -- no --> d[Says why] --> e[Check again] --> b
    c -- "needs new firmware" --> f[Link to the update steps]
    c -- yes --> g{Can the pianist<br/>be heard?}
    g -- "microphone or MIDI keyboard" --> h[All three modes offered]
    g -- neither --> i[Play along only, ungraded]
    h --> j[Start: the real keys light,<br/>the bottles play]
    i --> j
```

1. If both a microphone and a MIDI keyboard are available, the pianist chooses which hears them.
2. With a linked microphone, they can go to the microphone test and come back. The way of
   listening saved there is used here.
3. Either instrument can be swapped for its on-screen version, and back, between practices.
4. If another practice is playing on the rig when the pianist presses **Start**, the page
   says so and asks whether to end it. Yes ends it and starts theirs; no leaves it
   playing, and their choices are free again.

### Flow C: load a song

```mermaid
flowchart TD
    a[Load a song: choose a file] --> b{Made before in<br/>this browser?}
    b -- yes --> c[Chosen at once; says it was made before]
    b -- no --> d[Progress: Read, Arrange, Fit to bottles]
    d -- Cancel --> x[The song is no longer made; none is added]
    d -- fails --> e[Says why] --> f{Next}
    f -- Try again --> d
    f -- Choose another --> a
    d -- made --> g[Song is ready: its facts and what was changed]
    g -- Use it --> h[Song chosen, at Melody]
```

The page may be closed while the song is made. Opened again in the same browser, it
picks the progress up where it is, and the song is made only once.

### Flow D: compose a song

1. The person opens **Compose a song**, describes it in a few words and presses **Compose**.
2. Progress shows Send, Compose, Fit to bottles, and which try it is on.
3. From there it is Flow C: ready and **Use it**, or a reason with **Try again** and **Choose another**.

The same words composed again give a new song.

### Flow E: piano alone, or listening only

- **Piano alone:** the person turns the bottles **Off**. The same song stays chosen and
  becomes a piano solo. Turning the bottles on again brings the duet back.
- **Listening only:** the person chooses the **Virtual** pianist. Both parts play, in any mode.

### Flow F: connection lost during a practice

```mermaid
flowchart TD
    a[Practice playing] --> b[Connection drops] --> c[Says it is reconnecting and keeps trying]
    c -- "back in time" --> a
    c -- "practice ended meanwhile" --> d[Shows how it ended]
    c -- "site restarted" --> e[Says the practice was lost;<br/>Start plays again]
```

### Flow G: watch a practice

The watcher opens a watch view from elsewhere on the site, such as the system check. They
see the rig and the piano move, and tap once to hear them. Leaving does not affect the practice.

## 4. Requirements

### 4.1 Opening the page

| ID | Requirement |
|---|---|
| PP-1 | The page shows which rig it plays with, how many bottles it has, and any linked board in use. |
| PP-2 | If no rig is available, the page says so and why, and Start is off. |
| PP-3 | Start is off until there is a song ready to play. |
| PP-4 | Instruments linked to the page stay linked after a reload and when moving to the site's other pages. |
| PP-5 | If something on the page fails unexpectedly, the page says so and suggests reloading. |

### 4.2 Song

| ID | Requirement |
|---|---|
| PP-10 | Site songs are listed by title, easiest first; the browser's added songs follow, each marked as kept on this computer or for this visit only. |
| PP-11 | The chosen song shows its bars, its tempo and the range of the pianist's notes. |
| PP-12 | Once a song is chosen, the card folds to one line with its title; **Change** opens it. |
| PP-13 | If two songs are chosen in quick succession, only the last one is shown and played. |
| PP-14 | Choosing another song sets Difficulty back to Melody. The other choices stay. |
| PP-15 | An added song can be forgotten, which removes it and its original from the browser. Site songs cannot. |

### 4.3 Adding a song

| ID | Requirement |
|---|---|
| PP-20 | A person can load a MIDI file (up to 2 MB) or an MP3, WAV or M4A recording (up to 64 MB). |
| PP-21 | A person can compose a song from a description of up to 300 characters. |
| PP-22 | Every loaded file is made into a duet, whatever is chosen under Who plays. |
| PP-23 | One song is made at a time. The page shows the time so far, the current step, the usual wait, and Cancel. Cancel stops the song being made as soon as possible: no more AI tries are spent on it, and it holds up no other song. |
| PP-24 | A finished song says how it was arranged or composed, and what was changed to fit the bottles: notes moved, dropped or folded, and any slowing. |
| PP-25 | A finished song waits for **Use it** and does not replace the song chosen meanwhile. Two exceptions take effect at once: the chosen song made again, and a duet asked for by turning the bottles on for the song still chosen. |
| PP-26 | If the AI arranger is unavailable, over its hourly limit, or gives no playable duet, a loaded file is arranged by fixed rules instead, and the page says so. That version is for this visit only, so adding the file again asks the AI again. |
| PP-27 | Composing has no such fallback. If it is unavailable or over its hourly limit, the page says so. |
| PP-28 | The same file added again, even renamed, gives the song already made (except as in PP-26). |
| PP-29 | Added songs are kept in the person's browser and never added to the site's songs. If the browser cannot keep one, it lasts for the visit and the page says why. |
| PP-30 | A song is refused, with the reason, if it cannot be read, has no notes, has over 20,000 notes, plays for over 15 minutes, copies a protected melody, or would lose too many notes to fit the bottles. |

### 4.4 Who plays

| ID | Requirement |
|---|---|
| PP-40 | The piano is one of **Real**, **On screen** or **Virtual** pianist. |
| PP-41 | The bottles are one of **Bottle rig**, **On screen** or **Off** (piano solo). |
| PP-42 | An instrument that is not linked cannot be chosen, and says so on its button. |
| PP-43 | Each linked instrument in use shows whether it answers, with **Check again**, and a link to the update steps if its firmware does not match. |
| PP-44 | At a real piano, the page says what hears the pianist and how notes are detected, or that nothing does. |
| PP-45 | A connected MIDI keyboard can hear a pianist at a real piano. If it is unplugged, the page falls back to the microphone, or to another keyboard if there is no microphone. |
| PP-46 | If a newly chosen bottle rig cannot be had, the page says why and goes back to the bottles chosen before. From Off, it stays Off. |

### 4.5 Difficulty

| ID | Requirement |
|---|---|
| PP-50 | The levels are **Melody** (right hand), **Easy** (adds one bass note), **Medium** (adds two bass notes) and **Hard** (adds chords). |
| PP-51 | Only levels the song's own music supports are offered. Melody always is. |
| PP-52 | The card is one line until **Change** opens it, and folds again once a level is chosen. **Change** is hidden if Melody is the only level. |
| PP-53 | The level changes only the piano part; the bottles' part stays the same. |

### 4.6 Practice mode and tempo

| ID | Requirement |
|---|---|
| PP-60 | **Play along:** the music keeps a steady tempo whatever the pianist does. |
| PP-61 | **Wait:** the music stops at each piano note until the right key is pressed. A key pressed up to a beat early counts, and the music does not stop. |
| PP-62 | **Follow:** the music follows the pianist's tempo. |
| PP-63 | Wait and Follow are off, with the reason, when nothing can hear the pianist. |
| PP-64 | Tempo runs from 30% to 200% of the song's own, in steps of 5%. |

### 4.7 Before Start

| ID | Requirement |
|---|---|
| PP-70 | The score shows the song exactly as the practice will play it, and updates with every choice that changes it. |
| PP-71 | If the piano part was moved to fit the keys, the page says how: octaves moved, notes in another octave, notes dropped. |
| PP-72 | The choices in force are listed beside Start: song, level, number of keys (unless Fit), mode, tempo and bottles. |

### 4.8 Piano and keys

| ID | Requirement |
|---|---|
| PP-80 | The site's piano can show **Fit** (the keys the song uses), **25** or **88** keys. On 25 or 88, the part is fitted to those keys. |
| PP-81 | A real piano shows its own keys, with no choice of size. |
| PP-82 | The on-screen piano is played by touch, mouse or computer keyboard, several keys at once, and sounds as it is played, also outside a practice. |
| PP-83 | **Computer keys** shows which letters play which notes. The letters start in the octave of the song's part and can be moved an octave up or down. When a lit key is out of their reach, the page shows which way to move. |
| PP-84 | **Next key** marks the notes that come after the ones to play now, on screen and on the real piano's lights. |

### 4.9 During a practice

| ID | Requirement |
|---|---|
| PP-90 | From Start until the practice ends, the song, instruments, level, mode, tempo, number of keys, and adding or forgetting a song are held. Stop is available once the site has accepted the practice, count-in included. |
| PP-91 | One bar of count-in comes before the song. |
| PP-92 | The keys to play light up while they are to be held. |
| PP-93 | The bottles and the carriage on screen move and sound as the rig reports them. |
| PP-94 | The score follows the music and shows the current bar. Scrolled by hand, it pauses for a few seconds, then follows again. |
| PP-95 | In Wait mode, the page names the keys it waits for. |
| PP-96 | Each heard note is graded as soon as its grade is settled, on its key and on the score, with running counts of to come, hit, early/late, wrong and missed. Each note shows whether it was wrong or missed. |
| PP-97 | If another practice is playing on the same real rig, Start says so and asks before ending it. A practice the same browser tab left behind is ended without asking. |
| PP-98 | If every rig is busy and none can be taken over, the page says so. |
| PP-99 | When the song ends, the lights over the keys flash three times. |

**Grades**

| Grade | Play along and Follow | Wait |
|---|---|---|
| Hit | Within 0.1 s of the note's time | From 0.1 s early to one beat after the music began to wait |
| Early / late | Up to 0.3 s off | Pressed sooner than that, or after more than a beat |
| Missed | No right key within 0.3 s | Does not arise: the music waits for the note |
| Wrong | Another key was pressed while the note was due | Another key was pressed before the right one |

### 4.10 Ending and interruptions

| ID | Requirement |
|---|---|
| PP-100 | A finished practice shows how many notes were right, the hardest bars, any habit of playing early or late, and any extra notes. If nobody was heard, no grades are given. |
| PP-101 | A stopped or failed practice shows no result. A failed one says why. |
| PP-102 | The graded score stays on the page until another choice or Start replaces it. |
| PP-103 | If the connection drops, the page reconnects by itself and carries on where the practice is. |
| PP-104 | If a person playing on the page's keys or a MIDI keyboard leaves and does not return within about 5 seconds, the practice stops. |
| PP-105 | Other practices play on without the page. After a reload, the page does not show the practice it left; its next Start ends it. A practice open in another tab is left alone, unless it is on the same rig (PP-97). |

### 4.11 More

| ID | Requirement |
|---|---|
| PP-110 | **Save plan file** downloads the song shown, for the bottle rig or the piano rig, to be played by that board without the site. |
| PP-111 | A system view shows each part a note passes through, and marks it working, on time, late or at fault. |
| PP-112 | A message view lists what the site and the rig say to each other. It holds still while it is being read. |
| PP-113 | These panels fold away while a practice plays. Whether each is open is remembered, separately for playing and not playing. |

### 4.12 Watch view

| ID | Requirement |
|---|---|
| PP-120 | Only the rig and the piano are shown, with one tap to turn the sound on. |
| PP-121 | A watcher cannot play, change or stop the practice. |

### 4.13 Every screen

| ID | Requirement |
|---|---|
| PP-130 | On a phone, the bottles, score and piano fit on one screen, and Start and Stop stay in reach without covering anything at the foot of the page. |
| PP-131 | On a laptop, the stage stays in view while the controls beside it scroll. |
| PP-132 | Any choice that is off says why, except while a practice holds them all. |
| PP-133 | Results, progress and errors are given in words, not by colour alone. |
| PP-134 | Pulsing stops for people who ask their device for reduced motion. |
| PP-135 | The page works in a browser that keeps nothing; choices and added songs then last for the visit. |

## 5. States of the page

| State | Start | Stop | Choices | Making a song |
|---|---|---|---|---|
| Loading, or no rig | Off | Off | Open | Open |
| Ready | On | Off | Open | Open |
| Making a song | On | Off | Level held; so is turning the bottles off, or on for a song with no duet | One at a time |
| Starting | Off | Off | Held | Held |
| Playing or reconnecting | Off | On | Held | Held |
| Done, stopped, failed or lost | On | Off | Open | Open |

## 6. Out of scope

- Accounts, and carrying songs or progress from one browser to another.
- A history of past practices or of progress over time.
- Editing a song's notes, or practising only some of its bars.
- Sharing an added song.
- The Microphone, Setup, System check, Firmware lab and How it works pages.

## Known gaps

Where the page as it is differs from the requirements:

| Requirement | What happens today |
|---|---|
| PP-23 | Cancel only stops waiting. The song is made to the end and then lost, and another may have to wait behind it. |
| PP-90 | A song that was ready before Start can still be chosen with **Use it** while a practice plays. The page then shows the new song's details over the practice still playing, and Start comes on again. Seen on the page. |
| PP-96 | Wrong notes are shown and counted as missed. |
| PP-97 | Start ends the other practice without asking, and neither person is told why. |
| PP-100 | The result opens with a line for engineers in Play along ("played 303 commands"). Seen on the page. |
| PP-133 | The grade of each single note, on its key and on the score, is shown by colour alone; only the counts and the result are in words. Read in the code. |

## Decisions

Made on 2026-12-26:

| Question | Decision | Requirement |
|---|---|---|
| Should Stop work before the site has accepted a practice? | No, as today | PP-90 |
| Should Cancel also stop the song being made? | **Yes, a change** | PP-23 |
| Should Start ask before ending another practice on a shared real rig? | **Yes, a change** | PP-97 |
| Should Forget song ask first, or offer an undo? | No, as today | PP-15 |
| Should wrong notes be counted apart from missed ones? | **Yes, a change** | PP-96 |
| Should mode, tempo and who plays be remembered between visits? | No, as today | Defaults in [Main flow](#2-main-flow) |
