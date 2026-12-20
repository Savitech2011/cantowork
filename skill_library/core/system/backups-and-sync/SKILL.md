---
name: backups-and-sync
description: Set up reliable folder backups or mirroring with robocopy, verify them, and schedule them to run automatically.
---

# Backups and sync

## Decide with the user
- What folders, to where (external drive, NAS, another disk, cloud-synced folder)?
- **Copy** (keeps files deleted at the source) or **mirror** (destination becomes an
  exact copy — deletions propagate)? Copy is safer; mirror only when asked.
- How often, and how many old versions to keep.

## Robocopy (built into Windows)
Copy new/changed files, keep everything at the destination:
```powershell
robocopy "C:\Users\me\Documents" "E:\Backup\Documents" /E /Z /R:2 /W:5 /XJ /FFT /NP /LOG+:"E:\Backup\backup.log"
```
Mirror (destructive at the destination — the workbench will ask for confirmation):
```powershell
robocopy "C:\src" "E:\mirror" /MIR /Z /R:2 /W:5 /XJ /FFT /NP /LOG+:"E:\mirror.log"
```
Dry run first with `/L` added — it lists what would happen without doing it.
Exclude junk: `/XD node_modules .venv .git $RECYCLE.BIN /XF *.tmp ~$*`.
Exit codes 0–7 mean success (1 = files copied); 8+ means failures — read the log.

## Versioned snapshots
For "keep the last N days", copy into a dated folder
(`E:\Backup\2026-10-15\…`) and delete folders older than N days afterwards — confirm
the deletion rule with the user once.

## Schedule it
Use CantoWork's `schedule_task`, or Windows Task Scheduler:
```powershell
$a = New-ScheduledTaskAction -Execute "robocopy.exe" -Argument '"C:\src" "E:\Backup\src" /E /Z /R:2 /W:5 /NP /LOG+:"E:\Backup\backup.log"'
$t = New-ScheduledTaskTrigger -Daily -At 9pm
Register-ScheduledTask -TaskName "CantoWork backup" -Action $a -Trigger $t
```

## Verify
A backup that was never restored isn't trusted: compare file counts/sizes, open a
few files from the backup, and check the log after the first scheduled run.
