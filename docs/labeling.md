# Labeling pages

The gold labels that every classifier and rot judgment is measured against. Types follow [taxonomy.md](taxonomy.md).

## Run it

```bash
uv run rot-inventory                                # refresh inventory.jsonl (optional)
uv run python experiments/fetch_bodies.py           # cache page bodies into runs/cache/bodies/
uv run --group experiments python experiments/cluster_pages.py   # optional: groups similar pages together
uv run rot-label                                    # then open http://127.0.0.1:8765
```

The labeler works offline. It reads `inventory.jsonl` and the cached bodies, calls neither Confluence nor the Keychain, and listens only on `127.0.0.1`.

**Where labels live:** `~/context-rot-data/labels.json`, or `$ROT_DATA_DIR/labels.json` if that's set in `.env`. They live outside the repo, so cleaning up a worktree can't remove them.
- A label saves when you press Enter, and also when you leave a page you've changed, as long as it has a primary type. If you changed a page but gave it no type, the tool asks before discarding.
- Each start copies the file to `backups/` with a timestamp and keeps the newest 30. Copies named `pre-move` are never pruned.
- If labels are found at the old in-repo path `labels/labels.json`, the tool refuses to start, so your work can't be split across two files.
- Run only one labeler at a time. Two servers would overwrite each other's saves.

## What to label

- **Primary type, for every page.** Choose by what the page is *for*, using the decision rules in [taxonomy.md](taxonomy.md).
- **Secondary types** only when roughly a third or more of the page is another type.
- **Rot is optional on each page.** Labeling rot takes much longer than labeling type, so label type for all pages and rot for a subset: all of your own pages, plus a spread of colleagues' pages across types and ages.
  - `current`: still useful and valid as it stands
  - `partly-stale`: still useful, but some of it is out of date (usually *update*)
  - `stale`: no longer useful as it stands (usually *archive* or *merge*)
  - `unsure`: can't tell without more context
- For anything not `current`, tick the reasons, **micro** (claims) or **macro** (purpose), and a recommendation. When a newer page replaces this one, tick *superseded* and give that page's URL or title: superseded-doc detection is the most valuable output, so these pairs matter most.
- **Skip** pages you can't judge. Skipped pages are left out of scoring.

## Keys

| Key | Action |
|---|---|
| `1`–`9`, `0`, `q`, `w`, `e` | Set the primary type (shown on each button) |
| Shift + the same key | Toggle a secondary type |
| `c` `p` `x` `u` | Rot: current, partly-stale, stale, unsure |
| `Enter` | Save and go to the next unlabeled page |
| `←` `→` | Previous / next page |
| `s` | Skip |
| `o` | Open the page in Confluence |
| `Ctrl`+`Enter` / `Esc` | Save from a text box / leave a text box |

## Keep it blind

The labeler shows no suggested types. Pages are grouped by the structure clusters when `runs/clusters.json` exists, which speeds up labeling, but no cluster names or guesses are shown. Don't look at classifier output before labeling, or the comparison would favor whichever classifier you'd seen.

## The file

`labels.json` maps page ids to labels. Each label records the `taxonomy_version` it was made under. If the taxonomy changes, relabel only the pages the change affects.
