# Anki Phonedeck

Review your Anki decks from your phone's browser, with no AnkiConnect exposure, no sync account and no Apache.

A small Python server runs next to Anki, serves a mobile-friendly web page, and forwards a short allow-list of actions to [AnkiConnect](https://github.com/FooSoft/anki-connect) on `localhost`. Your phone only needs network access to the computer (same Wi-Fi, or a VPN).

## Features

- Responsive, touch-friendly UI with light and dark themes
- Deck list with new / learning / review counts
- Review cards with Again / Hard / Good / Easy, plus Undo
- Card images and `[sound:...]` audio
- Keyboard shortcuts: `Space` show answer (or Good), `1`–`4` answer, `U` undo, `Esc` back
- Optional password; "Add to Home Screen" support

## Install

Requires Python 3.8+, Anki with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on (code `2055492159`). The server has no other dependencies.

```sh
pipx install git+https://github.com/esrieger/anki_phonedeck
# or, from a clone:
pipx install .
```

AnkiConnect needs no configuration changes: its default of `127.0.0.1:8765` is what Phonedeck uses.

## Run

Start Anki, then:

```sh
anki-phonedeck
```

It prints an address like `http://192.168.0.10:8000/`. Open it on your phone.

| Option | Default | |
| --- | --- | --- |
| `--host` | `0.0.0.0` | Address to bind. Use `127.0.0.1` for this computer only. |
| `--port` | `8000` | Port to listen on. |
| `--anki-url` | `http://127.0.0.1:8765` | Where AnkiConnect is. |
| `--password` | none | Require a password (any username). Also `ANKI_PHONEDECK_PASSWORD`. |
| `-v` | | Log every request. |

## Security

- Only these AnkiConnect actions are forwarded: `deckNamesAndIds`, `getDeckStats`, `guiDeckReview`, `guiCurrentCard`, `guiShowAnswer`, `guiAnswerCard`, `guiUndo`, `version` (plus media fetches). Nothing can delete or edit your collection.
- Anyone who can reach the server can review your cards. Use `--password`, a VPN or a firewall. The password uses HTTP Basic auth over plain HTTP, so it is only protected on a network you trust.

## Notes

- Reviewing drives Anki's own review screen, so Anki must stay open, and the card shown on your phone is the one Anki is showing.
- Browsers only run service workers over HTTPS, so there is no offline mode.

## Development

```sh
python -m anki_phonedeck -v
python -m unittest discover -s tests
```

## License

BSD 3-Clause, see [LICENSE](LICENSE).
