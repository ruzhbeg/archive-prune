# archive-prune

Evaluation runs write dated tarballs into a shared directory and nothing ever
removes them. archive-prune deletes archives past an age threshold while a
retention floor protects the newest N files, so a quiet week cannot wipe the
last copy of the most recent run.

## Behaviour

- `--older-than` takes a compact duration: `45m`, `12h`, `30d`, `2w`.
- `--keep` protects the newest N entries by mtime even when they are old.
- Ordering is newest first on `(mtime, file name)`, so ties are deterministic.
- Symlinks and directories are skipped and never followed.
- `--dry-run` prints the plan and exits without touching the filesystem.
- `--json` emits the same plan as one object for report pipelines.

## Usage

    python -m archive_prune old/ --older-than 30d --keep 3 --dry-run

Sample output:

    keep   eval-2024-05-02.tar.gz  protected (floor)
    keep   eval-2024-05-09.tar.gz  protected (floor)
    prune  eval-2024-03-11.tar.gz  age 78d
    plan: 1 removable, 2 protected, 41.2 MiB

## Edge cases

- A directory that does not exist is an error, not an empty plan.
- `--keep 0` prunes everything past the threshold; dry-run first.
- Files younger than the threshold are never removed, whatever `--keep` says.

## Tests

    python -m unittest discover -s tests -v

## Limitations

Deletion is immediate and not journalled; run against a snapshot when the
archive directory is the only copy. mtime is the only age signal, so restored
files can look older than they are.
