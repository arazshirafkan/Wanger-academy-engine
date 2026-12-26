# Backup and restore

[فارسی](backup-and-restore.fa.md)

A full backup is one file with every project, document, voice recording, image, video, account,
and setting. It is checked right after it is made.

## Make a backup

Settings → Backup and restore → **Make a backup**. Download the file and keep a copy on another
disk or computer. A backup on the same disk does not help when that disk fails.

**Automatic backup** makes one every day or week and keeps the number you choose. The application
must be running at that time; a missed backup is made after the next start. A failure is shown on
the same page and in the notifications.

## Encrypted or not

| | Without a passphrase | With a passphrase (12+ characters) |
|---|---|---|
| Who can open it | Anyone who has the file | Only someone with the passphrase |
| Saved API keys and platform connections | Left out; enter them again after restoring on another computer | Included |
| Lost passphrase | – | The backup cannot be opened by anyone |

## Restore

1. Settings → Backup and restore. Choose a backup, or upload one from your computer.
2. Press **Restore** and confirm. The file is unpacked and checked beside your current data.
3. Close the application and start it again. The switch happens at that start.

Your current data is not deleted. It moves to a folder named `….before-restore-<date>` next to the
database. Delete that folder yourself when you no longer need it. If the computer stops during a
restore, the next start finishes or discards it.

After a restore everyone must sign in again. Posts that were waiting to be sent are stopped so
nothing is published twice; they show a message, and you send or schedule them again.

## New or empty computer

Install the application, then either create a temporary owner account and restore from Settings, or
use the terminal with the application closed:

```bash
wanger-academy infra backup-verify backup.zip
wanger-academy --database NEW_FOLDER/wanger_academy.db infra backup-restore backup.zip
```

Encrypted files end in `.wbk`; add `--encrypted`. The passphrase is asked for, or read from
`WANGER_BACKUP_PASSPHRASE`. `infra backup-full FILE` makes a backup from the terminal.

If media encryption (`WANGER_FILE_ENCRYPTION_KEY`) was on, the new computer needs the same key. A
backup never contains that key.

## Test your backups

Restore one into an empty folder every few months and open a project. The older commands
`infra backup-bundle` and `infra restore-bundle` still work, but cover databases only.
