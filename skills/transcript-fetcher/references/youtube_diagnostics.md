# Diagnosing a failed YouTube or Vimeo fetch

Run the failed command again with `--json-errors --debug`. The last
stderr line is the JSON envelope; the lines before it, prefixed
`[transcript-fetcher]`, show the proxy map and one line per yt-dlp call. What is different for Vimeo: §5.

## 1. Read `details.reason`

| `reason` | Exit | What happened | Next step |
| --- | --- | --- | --- |
| `auth` | 5 | Every attempt that got an answer was refused (HTTP 401/403). No track list was read. | Retry later. Compare networks (§3) before drawing any conclusion. |
| `sign_in_required` | 5 | The message asks for a login. YouTube: age gate, private or members-only video. Vimeo: see §5. | `--cookies-file` from an account that can open the video. |
| `password_required` | 5 | Vimeo only: the video has its own password. | The skill has no option for it; ask the owner. |
| `rate_limit` | 6 | HTTP 429, the "not a bot" check, or a session limit. The ladder stopped at once. | Wait, then retry with fewer requests in a row. |
| `network` | 3 | DNS, connection or proxy failure; one retry was already made. | Check the proxy (§2), then retry. |
| `timeout` | 3 | yt-dlp did not finish within `--timeout-sec`. | Retry; raise `--timeout-sec` on a slow network. |
| `unavailable` | 3 | The source says the video is removed, geo-blocked, not started yet or unavailable. Vimeo: also embed-only. | None from this skill. |
| `withheld` | 3 | yt-dlp reports that it had to drop caption tracks (PO token). They may exist. | Retry later. |
| `no_track` | 3 | The track list was read and the languages are not in it. | Another `--lang`. If the message says `Not checked:`, those tracks were hidden by a refusal or a timeout — retry. |
| `empty_track` | 3 | Tracks downloaded but contained no text. | Another `--lang`. |
| `unknown` | 3 | yt-dlp failed in a way the skill does not recognise. | Read `details.attempts[].detail`. |

`details.attempts` has one object per yt-dlp call: `kind`, `lang`,
`outcome`, `stage` (`webpage`, `player_api`, `video_api`, `subtitle_list`,
`subtitle_download`, …, or `unknown`), `http_status`, `duration_sec`,
`retry`, `sign_in_required`, `detail`, `warnings`. URL credentials, URL queries and cookie
or authorization headers are removed from the text.

An HTTP 403 does not stop the ladder: a later call for another track
has succeeded after an earlier one was refused.

## 2. Which proxy the process actually uses

yt-dlp takes its proxy map from Python's `urllib.request.getproxies()`.
On macOS that reads the system settings **only when no `*_proxy`
variable is set**. One variable is enough to switch them off —
`no_proxy` alone included, which gives a direct connection. Compare:

```bash
scutil --proxy                  # macOS system settings
env | grep -i _proxy            # what the shell passes on
"$SKILL/scripts/.venv/bin/python" -c \
  'import urllib.request; print(urllib.request.getproxies())'   # what yt-dlp gets
```

`--debug` prints the last one too (`proxy map seen by this process`),
without credentials. To send one run through a given proxy, put
`HTTPS_PROXY=http://127.0.0.1:1082` before the command; it affects only
that run.

## 3. Before saying "the IP address is blocked"

- HTTP 403 means this request was refused — nothing more.
- Compare like with like: the same video and flags, run back to back
  through network A and network B, and the same for a second video. Only
  a consistent difference between the networks supports a conclusion
  about the IP address.
- yt-dlp's `There are no subtitles for the requested languages` proves
  nothing after a refused player request: the list was never received.
- Exit code 0 from a manual yt-dlp run proves nothing either, unless a
  non-empty `.vtt` file appeared.
- Do not change the user's proxy or pass browser cookies because of a
  403 alone. Cookies are the fix only for `sign_in_required`.

## 4. Checking yt-dlp without the skill

```bash
SKILL=/path/to/transcript-fetcher
dir="$(mktemp -d)" && (
"$SKILL/scripts/.venv/bin/python" -m yt_dlp \
  --ignore-config --no-cache-dir --skip-download --ignore-no-formats-error \
  --sub-langs ru-orig --sub-format vtt --write-auto-subs \
  --socket-timeout 12 --retries 0 --extractor-retries 0 \
  --output "$dir/%(id)s.%(ext)s" -- 'https://youtu.be/<id>'
printf 'yt-dlp exit = %s\n' "$?"
find "$dir" -type f -name '*.vtt' -size +0c -print
)
```

Check three things: the API warnings, the exit code, and whether a
non-empty `.vtt` was printed. Without `--ignore-no-formats-error`
yt-dlp fails at choosing a video format before it writes captions that
were available.

## 5. Vimeo

Checked on yt-dlp 2026.12.12.

- **Which address is requested.** Without cookies yt-dlp refuses a
  `vimeo.com/<id>` page ("The web client only works when logged-in"),
  public videos included. So without cookies the skill asks for
  `player.vimeo.com/video/<id>`; `--debug` shows it. This covers
  `/<id>`, `/<id>/<hash>` and `/channels/<name>/<id>`. With cookies the
  link is used as given.
- **`sign_in_required`** is left for other pages, such as
  `vimeo.com/event/…` and `/ondemand/…`, and for cookies that Vimeo no
  longer accepts. It does not prove that the video is private.
- **`auth` with HTTP 401.** The player refused the request. One known
  cause is an unlisted video without its hash: pass the full link. Some
  other videos get 401 too; the cause is not known.
- **`auth` with "blocked due to its TLS fingerprint".** yt-dlp prints
  this for HTTP 403 and HTTP 429 alike and drops the status, so a rate
  limit on the page is reported as `auth`. Retry later. Do not follow
  its advice to use `http://`: it exposes cookies.
- **`no_track` although the player shows captions.** Vimeo names an
  auto-generated track after the spoken language, e.g. `es-x-autogen`.
  Pass that language: `--lang es`.
- **HTTP 403 on an HLS or MPD manifest** concerns the video file. The
  caption list comes from the player page, so the warning stays in the
  notes and does not decide the result.
