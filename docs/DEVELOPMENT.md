# Developer notes

Paths and commands below are from the repository root.

## Layout

| Path | |
|---|---|
| `apps/jap_ridetube` | the app (Node 8, the iDrive's own app runtime) |
| `kit/` | the idrive7-apps app kit, trimmed to the modules RideTube uses |
| `native/jap-ridetube-d` | the service on the car: player, fetcher, account, search, thumbnails |
| `native/ytdec` | the H.264 decoder that draws into the renderer's video layer |
| `native/mgu-render-id7-touch` | Full-width touch, the optional Store tool that gives apps the screen's left edge |
| `tools/release.py` | lays out the Store catalog (`catalog.json` and its assets) |

## Build and test on a computer

```sh
node kit/tools/test_runtime.js && node kit/tools/test_life.js && node kit/tools/test_parked.js \
  && node kit/tools/test_qr.js
(cd native/jap-ridetube-d && node test/test_ytd.js && node test/test_thumb.js && python3.12 -I test/test_ytfetch.py)
(cd native/ytdec && make test && make target)     # make target needs Docker
node tools/test_sequences.js --seed 1     # command sequences against the service (stop, quality, pause, seek during a start)
tools/check_node8.sh     # the car runs ytd.js and the app on Node 8: node --check in the node:8 image (Docker)
```

A release needs an `oap-sdk` folder extracted from a BMW app you own (`node kit/tools/extract_sdk.js
<javascript/app.js of a BMW app>`; never commit it), then:

```sh
python3 kit/tools/build.py jap_ridetube && node kit/tools/test_ridetube.js
export MGU_STORE=<a clone of the MGU Store>
(cd native/jap-ridetube-d && ./build.sh)      # jap-node22 is built in github.com/JustAnotherPU/mgu-apps
python3 tools/release.py      # dist/release/ (with mgu-apps' jap-node22, sha256-pinned): upload every file to a GitHub release tagged "catalog"
```

The tests need Node 18 or newer, Python 3.12 and ffmpeg.

## Translations

The app's menus come in the languages listed in the [README](../README.md). To add one:

1. Copy `kit/runtime/locales/fr.json` to `kit/runtime/locales/<code>.json`, where `<code>` is the two-letter
   language code (`sv` for Swedish, `pl` for Polish). Keep the keys, which are the English text, and translate
   the values.
2. Keep every `{placeholder}` as it is. A key with `|` in it is a plural: write the singular and the plural form,
   separated by `|`.
3. Keep the rail names (Home, Subs, Later, Playlists, History) short: each has about 90 pixels.
4. Add the language to the Language setting in `apps/jap_ridetube/app.json`: its code and its own name
   (`["sv", "Svenska"]`).
5. Run `node kit/tools/test_runtime.js`. It checks that every string has a row, that the placeholders match and
   that the fonts have every letter.

Auto and the car's menu for RideTube pick up the new language by themselves. A language that needs more than
two plural forms, or letters outside the Latin fonts, takes a little more work in the code: say so in the pull
request and I will help.
