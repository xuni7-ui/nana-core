# Recovery and operational boundaries

`./nana status` and `./nana health` identify the current owner; Inspector is read-only.
Failed preflight/start returns START_BLOCKED. Never repair a corrupt config by
silently loading defaults. Keep its failure evidence; restore only a known valid
non-secret host config through CAS. An init typo is not permission to create Nana.

A crashed **dead** owner can be fenced by the original Store/Runtime at startup.
A live PID with stale lease is blocked, never killed or displaced automatically.
An old owned socket is removed only after the original writer lock is acquired.
A foreign regular file/symlink at the control path is rejected. Duplicate startup
is blocked by the original flock/lease; no second process can become a writer.

`./nana stop` requests pause→revoke→stop and waits for confirmed exit.
`./nana emergency-stop` uses the same safe control path. If the receipt or verifier
is missing, keep UNKNOWN and do not resend effects/messages/provider calls. Do not
kill arbitrary PIDs or remove locks to force startup. A machine failure may need
trusted host intervention; this bundle does not grant system-wide privileges.

Stopped consistent backup:
`./nana backup --output /private/checkpoint.db`
The DB, privacy journal and JSON metadata include checksum/time/identity. It is a
quarantined review copy, **not runnable**. It does not grant an independent writer.
For runnable relocation/recovery use MIGRATION.md's lawful SubjectPackage. A lone
backup cannot prove the old host is fenced: do not silently activate it. Disaster
recovery with lost-source authority requires separate lineage attestation; this
release does not pretend to solve distributed split-brain.

When the owner is stopped, `./nana compact-storage --home /private/subject`
can return SQLite's already-unused pages to the filesystem. Use the result's
`allocated_bytes_reclaimed` to measure the actual change across the database
family. The operation retains the event chain, remaining bodies and the
withdrawal journal. It requires enough free space for the SQLite rewrite and
the configured disk reserve. A pinned reader can defer the operation.

An existing managed review copy with missing memory bodies can be repaired
from its subject's cold backup while the owner is stopped.

```sh
./nana rehydrate-cold-copy --home /private/subject \
  --archive /private/checkpoints/cold.db --review-copy /private/checkpoints/review.db \
  --scope project-work --entity-id project-user --privacy PROJECT --memory-id MEMORY_ID
```

Repeat `--memory-id` for up to 64 supplied IDs in a batch. The command checks
the live source and withdrawal journal. The result stays quarantined.

Use `detach-cold-copy` with the same options to move selected retained note
bodies out of an existing managed review database. The stopped Subject's own
database stays intact. Keep the registered archive at its original private path.
The review Store reads the verified bodies from there and still follows the
original withdrawal journal. Use `rehydrate-cold-copy` to make the selected
bodies local again. Detaching does not itself reclaim allocated SQLite pages.

For an explicit maintenance window on an authoritative stopped Store, reuse a
registered, fully verified cold archive to place up to 64 retained note bodies
in cold storage.

```sh
./nana detach-cold-main --home /private/subject \
  --archive /private/checkpoints/cold.db --scope project-work \
  --entity-id project-user --privacy PROJECT --memory-id MEMORY_ID
./nana compact-storage --home /private/subject
```

Keep the archive and its withdrawal link at the registered private path.
Supporting releases open this layout through the same Store and event schema.
The database header fences older writers. The usual backup and replay create
self-contained quarantined copies with the standard layout for old readers.
Measure net storage using both the Store and all referenced archives. A new
full archive can cost more space than detaching the selected notes reclaims.

For a new compact archive, add `--compact` and supply an unused private archive
path. The command writes the selected compressed bodies and their original
withdrawal links before switching the live Store. Compact archives are intended
for independently sourced, explicitly retained notes. Keep an ordinary
verified backup for full recovery. A retry can use the same archive and note
selection after an interrupted Store switch. The compact layout requires a
release that supports its archive codec.

To switch to an older release or use portable V1 export, stop and run
`./nana rollback-cold-main --home /private/subject` with a supporting release.
It restores the surviving bodies and switches the header in the same SQLite
transaction. Keep all referenced archives available for the rollback.

Logs: <home>/runtime.log and runtime.log.1, bounded sanitized health/queue metadata.
Foreground output reports lifecycle, never secret/transcript/raw thought by
default. Provider attempt/error/parser metadata remains in the original governed
Store; Inspector's metadata view is read-only. `chat` prints wording only on the
private user's terminal; avoid redirecting transcripts to shared logs.
