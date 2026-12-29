---
name: amv-master
description: Full-song AMV / anime edit workflow with a GPU renderer - music map, verified shot library, beat-anchored ledger, crafted transitions and effects, RIFE retiming, 1080p60 and 4K60 masters, frame-level QA. Use when the user asks for an edit, AMV, beat sync, cutting to the rhythm, a slowed or velocity edit, a preview, a 4K60 master, or wants an existing music edit fixed or made more impressive.
---

# AMV Master

Ledger-driven editing. The ledger is the edit: one Python list, rendered identically at 720p preview, 1080p60 and 4K60.

- `scripts/amv.py`: engine (lint, retime, RIFE, upscale, camera, beat FX, transitions, encode)
- `scripts/beats.py`: three-band onsets, grid fit, cut-versus-onset table
- `scripts/verify.py`: full decode plus contact sheets around every cut
- `scripts/dense.py`: 15 frames around every transition on one row; `scripts/part_check.py`: checks one finished part
- `scripts/backends/`: RIFE, Real-ESRGAN anime and BiRefNet wrappers; `get_models.py` downloads the weights (see `README.md`)

Use a Python environment with CUDA PyTorch for rendering; run with `python -X utf8`.

## Workflow

1. **Ask for the taste rules** (text or not, speed changes, orientation, how visible transitions should be) and write them down before editing.
2. **Map the music.** Run `beats.py`, look at a spectrogram, write sections and `T(n)=t0+p*n`. List off-grid events too: risers, vocal curls, stabs, silences, kick rolls, last hit. The agent cannot hear; the map is measurement, so say so.
3. **Watch the footage densely.** Contact sheets every 0.1-0.15 s with labels from the exact frame index (`cap.set(1,i)`, label `i/fps`). The ffmpeg `fps=` filter shifts labels by up to 0.3 s. Record in, out, subject x, action apex, direction, energy. Flag wrong characters, end cards, native cuts, black flicker frames.
4. **Write the ledger.** `shot(beat, source, [in,(beat,src),...,out], (z0,cx,cy,z1,cx,cy), transition, hits, bar, note)`. Pin the gesture apex to a transient with an anchor.
5. **Lint** with `Project.check()`: contiguous frames, speed at most 1x, no reused source window.
6. **Preview early** (`fast=True`, 720p, frame blending, a few minutes). Give it to the user before polishing.
7. **Review every cut** with `verify.py`, fix the ledger, repeat.
8. **Stop and wait for approval.** Deliver only the preview. Do not start a 4K60 render until the user has said the edit is good ("looks good", "approved"). An earlier request for 4K does not count as that approval. The full 1080p master waits for it too.
9. **After approval**: render the masters from the same ledger (RIFE and upscale are cached per shot, so an edit only re-prepares changed shots) and verify them.

## Story and structure

- Give the edit one idea and an arc: tease, strike, breathe, violence, calm smirk. Decide what the character does to the viewer in each section.
- Pick one recurring object and one signature wipe. Keep the wipe for section changes only.
- Colour is structure: one palette per section; cross palettes only on a section boundary or a downbeat.
- One new trick per drop, strongest in the last. No trick in two drops as the main event.
- Before a drop: slow the last gesture (tape stop), push in on the eyes, 4 black frames, slam on the kick (`slam`).
- Breakdown: one or two long holds, almost no effects.
- One rewind at most: reversed source times plus `re=1`, placed in a silence.
- Hero close-ups (`hero=1`): longer hold, slow push-in, soft glow, 40% beat motion. Four or five per song.
- Let the last shot lead back into the first frame so the video loops.

## Pacing rules

- Intro: 4-beat shots, soft or burn transitions, letterbox. Open the bars once, on the first drop. Bars that come and go look like a mistake.
- Drop: cuts on beats 0, 1.5, 2.5, 4 of a bar and variations, 1 to 3 beats per shot. Follow each fast group with a 2.5 to 3 beat face hold.
- Break: one or two long shots. Hold back effects so the next drop lands.
- Four-on-the-floor: cut every 2 beats and let the zoom pulse carry each kick.
- Kick roll or stutter: keep one shot, hit it with alternating zoom, rgb and glitch.
- Dropout stabs: same picture, hard re-frame on each stab (`('step',(n,z,cx,cy),...)`).
- A second drop answers the first with a new palette or angle. Interleave one contrasting shot into every monochrome run.
- Payoff on the downbeat, end on the last hit, then black.
- Whips follow screen direction. The gesture leaving a shot should point to the next.
- The cut may lead the transient by up to 2 frames, never lag it.

## Transitions (frames at 60 fps, before/after the cut)

| Name | Window | Parameters | Use |
|---|---|---|---|
| cut + `shake` hit | 0 | hard cut, then position and rotation shake decaying over 12-16 frames | kicks |
| whipL/R/U/D | 7/11 | film strip: next shot hangs on the edge of this one, position .5u^2.6 then 1-.5v^3.6, blur .9x velocity | motion carries across |
| punch / pull | 6/11 | zoom +75% then from 70% / -22% then from 195%, radial blur | close-ups, reveals |
| slam | 14/12 | breathe out 5%, rush in, 4 black frames, land from 160% | drop entries only |
| match | 10/13 | `match=((ax,ay,zoom),(bx,by,zoom),(screenx,screeny))`, 6-frame blend | object to object, eyes to eyes, shape to shape |
| pupil | 14/8 | `eye=(x,y)`, camera flies to 6x, next shot opens inside the iris | once, at the peak |
| tail | 11/13 | dark blurred streak sweeps the lens, next shot behind it | section changes only |
| matte | 12/6 | next subject arrives first with its mask, background lands on the beat | strong silhouette over another palette |
| spin/spinR | 6/11 | .75 rad out, .55 rad in, rotational blur | swirls |
| glitch | 3/6 | 26 slices, .20 offset, RGB .014, slices swap A and B | syncopation, colour change |
| blade/bladeR | 4/9 | slash line, halves slide apart | knife, blade |
| iris | 8/6 | refracting lens ring, `at=(x,y)` | round shapes |
| panels | 6/8 | five staggered strips | poses |
| burn | 12/14 | one directional burning edge (74% position, 20% coarse noise) | calm sections |
| soft / dip / flash / black | 16/16, 12/14, 0/9, 4/6 | dissolve, through black, tinted light, fade then hard in | breath or hit after silence |

Craft rules behind the numbers:

- Peak speed lands on the cut frame and is the same on both sides (S-curve). A slower incoming side looks like a stumble.
- A whip that shows only one picture leaves an empty blurred frame at the cut. Slide both pictures as one strip.
- Flash with a screen blend, not by adding light, so faces keep detail. Fade a ripple out at its own centre or it looks like a target.
- Two-picture transitions use live handles on both sides, never a frozen frame. Handles stop at native cuts automatically.
- Mask and clip share one transform and one motion blur; feather the mask by about 2.5 px at 1080p.
- For a match cut, measure the shape's position and size in both frames and check the three frames around the cut.
- Noise wipes with fine noise look like confetti. Keep the noise coarse and the direction dominant.
- Speed curve per shot: enter fast, settle into slow motion, never above 1x (the lint warns above it).

Do not repeat one transition type more than twice in a row.

## Beat effects (units of picture height)

- Kick: zoom .032, shake .0045/.0065, RGB .0016, decay exp(-d/5.5); downbeat x1.35.
- Syncopated accents: measure them per 16th of the bar with `beats.onsets`, then pass `sync=((position, strength),...)`. Put off-beat cuts on those positions.
- Hits: `zoom` .11, `rgb` .009, `shake` .016/.020, `flash` .38 (3-frame decay), `glitch` 6 frames, `ripple` 26 frames.
- `trail=.5`: light echo, only on action silhouettes.
- Neon sources: vibrance instead of plain saturation, plus `sat=.85` on the shot. Dark shots: `maxlift`. Drop hits get a short horizontal streak.
- Finish: bloom above .62, soft shoulder at .85, vignette .22, fine grain, small per-section tint.
- Every effect needs a musical reason. If a face is unreadable for more than about 8 frames, reduce it.

## Retiming

- Drop held frames first (2D runs on 2s and 3s), then interpolate only inside the shot.
- A hold stays a hold: interpolate only in its last 90 ms.
- Mean frame difference above 38/255 means native cut or smear: switch, never morph.
- Run `Project.scan()` before rendering; library timecodes can be one frame early and show a flash of another scene.
- Trim a shot before its native cut. A 0.13 s source window needs frame-by-frame checking.

## 4K master and PC load

- Cache pictures at 5120x2160 (4x network for 1080p sources, 2x for 1440p) so the 3840x2160 crop is sampled at 1:1.
- Sampling coordinates must be float32. In fp16 they jump by more than one pixel at 4K and every edge becomes a staircase. Check 1:1 crops, not downscaled stills.
- `gentle()` sets below-normal priority, 6 of 12 logical CPUs and few threads; ffmpeg children inherit it. `rest()` waits while the GPU is hot or memory is short.
- `AMV_FAST=1` in the environment lifts the CPU cap (all CPUs, normal priority) and keeps the memory and temperature guards. Use it when the user asks for speed. Decoding and encoding run in threads beside the GPU work; ten seconds of 4K60 render in about 1.5 to 2 minutes on an RTX 3080 Ti, plus prep.
- Have your edit script run prep and render as separate processes per part. Prep holds the big models (the matte model alone needs 6 GB), the render needs about 8 GB in total.
- The user may open Unreal or a game at any time. Check that a part exists after each process; do not trust an exit code behind a pipe.
- `pdir=` writes `partNN.mp4` with its piece of the song for viewing. Deliver each part when it is checked, then join the silent parts and mux the whole song once.

## Verification checklist

- Full decode, exact frame count, constant fps, BT.709 tags, audio length and offset.
- Contact sheet of every cut at -6,-3,-1,0,+2,+5 and four points inside each shot. Look at all of them.
- Black, duplicate or wrong-character frames, end cards, subtitles, cropped heads.
- `beats.py song.wav ledger.csv 60`: explain every cut more than 3 frames from an onset. Dense songs give a high score by chance (random times can already land within 2 frames most of the time), so compare with random times or strong onsets only.
- Look at several interpolated frames at full size for warped faces and hands.
- State that sources were upscaled when the 4K master comes from 1080p.

## Rules

- Never overwrite an approved version. Check free disk space before a master.
- Frame numbers are zero-based, ends exclusive; compute `round(seconds*fps)` from absolute time so errors do not accumulate.
- **Render in parts, then join.** `render_parts(P, out, H, beats)` splits at shot boundaries near the section starts, writes one video-only file per section, joins them with ffmpeg concat without re-encoding, and muxes the song once over the joined video. After a fix, only the parts whose shots changed render again.
- After joining, check the frame count, that every timestamp step is exactly one frame, the frames on both sides of each seam, and the audio offset.
- Upload or publish only when asked.
- OpenCV and ffmpeg defaults mix BT.601 and BT.709. Pass the matrix explicitly on read and write, as `amv.py` does.
