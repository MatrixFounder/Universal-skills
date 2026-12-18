# Subtitle Fallback Policy

Each supported source has a fallback **ladder** — an ordered list of
`(kind, lang)` pairs the adapter walks until one succeeds. The goal is
to maximise transcript fidelity while still completing the request when
the user's first-choice track does not exist.

## 1. Default ladder for Russian content (`--lang ru`)

```
1. manual : ru        # user-uploaded human captions          (best)
2. auto   : ru-orig   # ASR of the original Russian audio     (good)
3. auto   : ru        # auto-translation TO Russian           (noisy)
4. auto   : en        # auto-translation to English           (last resort)
```

If the only successful track is step 4, the adapter sets
`quality_flag = "english_auto_translation"` in the JSON stat sidecar.
Callers MUST surface this to the end user.

With `--lang en` the same step is the requested language. The flag then
depends on the track: set for a machine translation (its URL has
`tlang`), absent for English speech recognition. If yt-dlp gives no track
data, the flag stays.

## 2. Default ladder for other languages (`--lang <lang>`)

```
1. manual : <lang>
2. auto   : <lang>
3. auto   : en        # last resort
```

The `<lang>-orig` step is skipped — it is a YouTube quirk that mainly
matters for non-English speech being mis-translated through English.
No step is repeated: `--lang en` tries `manual:en`, then `auto:en`.

On Vimeo every `auto:<lang>` step asks for `<lang>-x-autogen`, Vimeo's
name for the auto-generated track.

## 3. Auto-first override (`--prefer auto`)

When the user is fairly sure manual captions on the source are
machine-uploaded garbage (or non-existent), they can flip the order so
ASR is tried first:

```
1. auto   : ru-orig
2. auto   : ru
3. manual : ru
4. auto   : en
```

The `manual` step still appears (it might be a real human transcription
for some videos and we should not categorically skip it).

## 4. What counts as "success"

A track is successfully fetched when a file `*.<lang>.vtt` appeared in
the working directory AND it contains caption text. yt-dlp's exit code
alone decides nothing:

- exit 0 without a file means "absent" only when the player data came
  back with media formats. If it did not and a warning carries HTTP
  401/403/429 or a bot check, that refusal is the result — yt-dlp still
  prints "There are no subtitles for the requested languages" and exits 0;
- a warning next to a valid file goes to `notes`; the fetch succeeded;
- an empty or undecodable file moves the ladder to the next track and
  never overwrites an earlier output.

The ladder stops early on HTTP 429 or a bot check, an explicit login
requirement, an unavailable video, and a second network failure in a row
(the first one is retried once). An HTTP 403 does not stop it: a later
call has succeeded after an earlier refusal. What a failure looks like
and what to do: [youtube_diagnostics.md](youtube_diagnostics.md).

Vimeo uses the same rules. Its refusals arrive as errors, with two
exceptions handled in `sources/vimeo.py`: a lost caption list is only a
warning, and a refused HLS/MPD manifest says nothing about captions.

## 5. What the `quality_flag` field means

The stat sidecar (`<out>.txt.stat.json`) carries a `quality_flag`
field. Possible values:

| Value | Meaning | Action for caller |
| --- | --- | --- |
| `null` | Track came from steps 1-3 of the ladder, or `--lang en` found English speech recognition | None — proceed |
| `english_auto_translation` | Only step 4 succeeded; with `--lang en`: the track is a translation | Warn the user before downstream consumption |

Future flags may include `low_confidence_asr` (when ASR confidence is
exposed by yt-dlp) and `partial_track` (when the VTT is suspiciously
short). They are not implemented yet — out of scope for v1.0.

## 6. Why this is a policy, not a hardcoded constant

The ladder is exposed as an iterable parameter on
`fetch_youtube_transcript(fallback_ladder=...)`. Callers that need a
different policy (e.g. always-English-only for a translation pipeline)
can pass their own. The CLI exposes the two most common policies via
`--prefer manual|auto`; the underlying API is more flexible.
