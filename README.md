# radioko for Linux

The desktop app of [radioko.com](https://radioko.com): live radio from around the world. Pick a country and play the
stations radioko features there, search them by name, city, genre or frequency, keep favorites, and control playback
from the keyboard's media keys and the desktop's sound menu.

It is a native GTK 4 / libadwaita app in Python, with GStreamer for playback. It is not a web page in a frame: there is
no web engine in it. It reads radioko.com's public station lists (`/ext/editions.json`, `/ext/<country>.json`, the same
lists the browser extension and the TV apps read) and plays each station's own HTTPS stream.

## What is here

| Path | What it is |
|---|---|
| `src/radioko/` | The app: `main.py` (window), `player.py` (GStreamer playback), `mpris.py` (media keys, sound menu), `net.py` (lists, logos), `rules.py` and `search.py` (radioko's rules and search, the same as the site's and the extension's), `selftest.py` (the silent self-check the CI runs) |
| `src/radioko.in` | The `radioko` launcher (meson fills in the paths) |
| `data/` | Desktop file, AppStream metainfo, icons, styles, and the words in 40 languages (`data/i18n/`) |
| `meson.build` | Build and install, used by the Flatpak and the snap alike |
| `com.radioko.Radioko.yml` | Flatpak manifest (builds this folder; see "Flathub" for the form Flathub needs) |
| `snap/snapcraft.yaml` | Snap recipe (core24, GNOME extension) |
| `tests/` | Unit tests, the search fixtures, the local stand-in server, the self-test runner, the screen recorder |
| `tools/` | `dev.py` (run from source), `screenshots.sh`, `flathub-manifest.py`, `export.sh`; `strings.mjs` and `search-fixture.mjs` run only inside radioko's private repository |
| `.github-workflows-ready/` | GitHub Actions workflows; they go to `.github/workflows/` in the public repository (`tools/export.sh` puts them there) |
| `screenshots/1.0.0/` | The store screenshots, to be served at `https://radioko.com/app/linux/1.0.0/` |

## Run it from source

Needs Python 3.10+, PyGObject, GTK 4.14+, libadwaita 1.5+ and GStreamer 1.22+ with the good, bad and libav plugins.

- Debian/Ubuntu: `sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav`
- Fedora: `sudo dnf install python3-gobject gtk4 libadwaita gstreamer1-plugins-good gstreamer1-plugins-bad-free gstreamer1-plugin-libav`

```sh
python3 tools/dev.py                        # from this folder, nothing installed
meson setup build && meson install -C build # or installed (prefix /usr/local)
```

## Tests

All tests are silent. The app plays into GStreamer's `fakesink`, muted, and every stream in a test is silence made on the
spot. Store screenshots show radioko.com's real lists, but the streams are replaced by local silence, and Radio Browser's
play counter by a local stand-in, so no test play is ever counted.

```sh
meson test -C build            # rules, search (held to radioko.com's own search), desktop file, metainfo
tests/selftest.sh out/fake     # the whole app against tests/fakeserver.py (needs ffmpeg; magick for logos)
tests/selftest.sh out/real real                       # radioko.com's lists and logos, silent stream
tests/selftest.sh out/fp fake flatpak run --filesystem="$PWD/out" com.radioko.Radioko   # the installed Flatpak
```

On Linux run them in a virtual screen with a session bus:
`dbus-run-session -- xvfb-run -a -s "-screen 0 1280x800x24" tests/selftest.sh out/fake`.

The self-test waits for the lists and logos, then plays a station. Its own stream is missing, so the app falls back to
the station's other quality; this checks that Radio Browser hears of the play exactly once. It then checks MPRIS
(status, title, art), AAC, HLS in MPEG-TS, and a short file posing as a live stream, which must end in an error and is
never counted. After that it covers a favorite, search, the country list, stop, and the narrow layout. It writes
`result.json` and the screenshots, and exits non-zero if any check fails.

Settings for it (environment):
- `RADIOKO_SELFTEST=<dir>` turns it on.
- `RADIOKO_SELFTEST_STATION`, `RADIOKO_SELFTEST_QUERY` and `RADIOKO_SELFTEST_ALSO` pick what it plays and searches.
- `RADIOKO_SELFTEST_PACE` adds a pause in ms between steps, for the demo video.
- `RADIOKO_LANG` and `RADIOKO_EDITION` fix the language and the country.
- `RADIOKO_DEBUG=1` logs the player.

## Packages

**Flatpak**:
- Runtime: `org.gnome.Platform` 51.
- Permissions:
  - network, for radioko.com and the streams;
  - Wayland with an X11 fallback, plus ipc and dri, for the window;
  - PulseAudio, for the sound.
- No other permissions. MPRIS uses the name Flatpak grants every app by default (`org.mpris.MediaPlayer2.com.radioko.Radioko`).

```sh
flatpak install --user flathub org.flatpak.Builder
flatpak run --command=flathub-build org.flatpak.Builder --install com.radioko.Radioko.yml
flatpak run --command=flatpak-builder-lint org.flatpak.Builder repo repo
flatpak run com.radioko.Radioko
```

**Snap**:
- Setup: core24, strict confinement, the `gnome` extension (GTK 4 and libadwaita from the `gnome-46-2404` platform snap).
- Plugs: `network` and `audio-playback`.
- MPRIS: an `mpris` slot with no name, so its bus name is `org.mpris.MediaPlayer2.radioko`. None of these trigger the Snap Store's interface reviews.
- Bundled in the snap: Python, its GObject bindings, and GStreamer's bad and libav plugins (HLS in MPEG-TS, AAC, WebP logos).

```sh
snapcraft            # or the snap workflow
sudo snap install --dangerous radioko_*.snap
```

## CI (GitHub Actions)

`tools/export.sh <folder>` writes this folder as the public repository, with the workflows in `.github/workflows/`:

- `ci.yml`:
  - unit and meson tests;
  - the app from source, on Ubuntu 24.04 in a virtual screen, against the stand-in and against radioko.com's lists.
- `flatpak.yml`:
  - builds with `flathub-build`;
  - runs Flathub's linter on the metainfo and the build, and on a `v*` tag also on the manifest in Flathub's form;
  - runs the installed Flatpak through the self-test;
  - keeps `radioko.flatpak`, the screenshots and `radioko-flatpak-demo.mp4` (the video a Flathub submission asks for) as artifacts.
- `snap.yml`:
  - builds the snap, installs it with its platform, and runs it through the self-test.
  - "Run workflow" with a channel publishes it. This needs the `SNAPCRAFT_STORE_CREDENTIALS` secret.

## Screenshots

Serve `screenshots/1.0.0/*.png` at these addresses (they are in the metainfo; Flathub copies them at build time):

- https://radioko.com/app/linux/1.0.0/playing.png (the default)
- https://radioko.com/app/linux/1.0.0/search.png
- https://radioko.com/app/linux/1.0.0/countries.png
- https://radioko.com/app/linux/1.0.0/narrow.png

They are the app's own window (radioko.com's US list, KEXP playing a silent stream), drawn in GNOME's Adwaita Sans font.
The flatpak workflow's artifact holds the same four drawn on Linux by the Flatpak (`out/flatpak-real/`).
`sh tools/screenshots.sh <that folder> 1.0.0` turns them into the files above, if they are preferred.

A new set gets a new version folder, so a published address never changes.

## Flathub

Before submitting, check Flathub's requirements (docs.flathub.org/docs/for-app-authors/requirements). As of November
2026 these apply here:

- **Generative AI.** Flathub manifests must not contain AI-generated or AI-assisted content, and disclosure does not
  exempt them. AI-generated code must be disclosed. AI tools must not open or automate the PR.
  - So the manifest in the Flathub PR is written by a person. `com.radioko.Radioko.yml` here is the CI's build file.
  - What Flathub's manifest holds:
    - runtime `org.gnome.Platform` 51 with sdk `org.gnome.Sdk`, and command `radioko`;
    - the six finish-args above;
    - one meson module, whose source is `type: git` with this repository's `url`, a `tag` and that tag's full `commit`.
- **History.** Apps that have existed only a very short time are generally refused (reviewers label them `too-new`).
  The public repository needs a sustained commit history and tagged releases before the PR.
- **Translations.** "Low quality, automated or machine-generated or mixed translations cannot be used."
- **Web wrappers.** Apps that embed local or remote content in a web engine without real desktop integration are
  refused. This app has no web engine.

Steps:

1. Create the public repository (for example `radioko-linux`), run `sh tools/export.sh <clone>`, then commit and push.
2. Serve the four screenshots (above). Then the flatpak workflow's linter should pass with no errors.
3. Tag `v1.0.0` and push the tag. The flatpak workflow then also lints the manifest in Flathub's form.
4. Fork `flathub/flathub`, with "Copy the master branch only" unticked. Make a branch from `new-pr` and add
   `com.radioko.Radioko.yml`.
5. Open the PR against `new-pr` on github.com, titled `Add com.radioko.Radioko`, and fill in the template:
   - its checklist;
   - a video of the app on Linux using the Flatpak (`radioko-flatpak-demo.mp4` from the flatpak workflow);
   - the AI disclosure.
6. Answer the reviewers. `bot, build` rebuilds the PR.
7. **Verification:**
   - During review the bot may ask for an empty `https://radioko.com/.well-known/org.flathub.VerifiedApps.txt`, to show
     the app will be verified.
   - After the merge, accept the invitation to `flathub/com.radioko.Radioko` (it needs GitHub 2FA, within a week).
   - Log in at flathub.org, open Developer portal → the app → Verification. Put the token it shows in that file, one
     token per line, served over HTTPS as plain text. Then press verify.
   - Alternative: a DNS TXT record `_flathub.radioko.com` holding the token.

## Snap Store

The owner does these once (they need his account):

1. Create an Ubuntu One account at login.ubuntu.com.
2. Register the name at snapcraft.io/register-snap, or with `snapcraft register radioko`. A person reviews name
   registrations. In the comment, say it is radioko.com's own app.
3. Make credentials for the CI:
   - Run `snapcraft export-login --snaps=radioko --acls package_access,package_push,package_update,package_release radioko-snap.txt`.
     This needs `snapcraft`, for example on any Ubuntu machine, or `brew install snapcraft`.
   - Store the file's content as the repository secret `SNAPCRAFT_STORE_CREDENTIALS`.
   - The credentials last one year.

Then the workflow publishes: Actions → snap → Run workflow → channel `edge`, and `stable` after a check. Since July 2025
every new snap and listing change is reviewed by the store before it is public. After that, set up the listing at
snapcraft.io/radioko/listing:

- screenshots, up to 5;
- category: Music and Audio;
- the website verified with the DNS TXT record the dashboard gives.

## A new version

1. Raise `version` in `meson.build` and add a `<release>` to the metainfo, with its date and two or three sentences.
2. Tag `vX.Y.Z` and push.
3. Flathub: a PR to `flathub/com.radioko.Radioko` with the new tag and commit.
4. Snap: run the snap workflow with a channel.

## What the app sends and keeps

- **Sends:**
  - radioko.com: the lists, and the logos radioko hosts;
  - each station's own stream, when it plays;
  - Radio Browser (`all.api.radio-browser.info/json/url/<id>`): one GET per press, when sound comes, as its terms ask.
    Never for a station of radioko's own registry.
  - Its User-Agent is `radioko-linux/<version> (+https://radioko.com)`.
- **Keeps, on the computer only:**
  - the country picked, favorites, recently played and the volume, in `<user data dir>/radioko/state.json`;
  - copies of the lists and the logos (as PNG), in `<user cache dir>/radioko/`.
- **Nothing else:** no account, no ads, no analytics.
- **The one link out:** "Open on radioko" opens the playing station's page on radioko.com in the browser.

## Licence

GPL-3.0-or-later (`LICENSE`). The metainfo is CC0-1.0. "radioko" and its logo are radioko's.
