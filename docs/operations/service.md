# Running cerp as a service (MPC001-120)

cerp runs as a supervised service under a dedicated low-privilege account. The service account can read its
configuration, write its own log and data folders, and read or write only the webos databases it is
configured for. Nothing else.

## Linux (systemd)

`packaging/linux/cerp.service` — install steps are in the file header. Highlights:

- runs as the `cerp` system user (no shell, no home outside `/var/lib/cerp`);
- `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, no capabilities, `NoNewPrivileges`;
- only `/var/lib/cerp`, `/var/log/cerp` and the folders you add to `ReadWritePaths` are writable;
- `systemctl reload cerp` sends SIGHUP (reloads `limits`, `exposure`, `kill_switches`); saving the files also
  reloads them (`server.reload_poll_seconds`);
- `systemctl stop cerp` lets in-flight calls finish for up to 30 s (MPC001-117).

### Space reclaim (MPC001-287)

`packaging/linux/cerp-vacuum.timer` starts `cerp-vacuum.service` weekly (Sunday 03:30, within 30 minutes),
which runs `cerp maintenance vacuum`: `VACUUM` on `dms.s3db` and every webos domain's copy, so the space of
deleted references and notes goes back to the disk. A database the web UI is using is skipped until the next
run, and a database is skipped when the free disk space is smaller than its size. Change the interval with
`systemctl edit cerp-vacuum.timer` (`OnCalendar=`). Give the vacuum service the same database
`ReadWritePaths` as `cerp.service`.

## Windows

`packaging/windows/install-service.ps1` installs the service with [NSSM](https://nssm.cc) under the virtual
account `NT SERVICE\cerp` and grants it exactly: read+execute on the install folder, read on the
configuration folder, modify on the log folder, and read (`-ReadOnlyData`) or modify on the database folder.
SQLite needs *modify* on the folder to create its `-wal` and `-shm` files when it writes.

The script also registers the scheduled task `cerp-vacuum` (weekly, `-VacuumSchedule "Sunday 03:30"`; pass
`""` for none), which runs `cerp maintenance vacuum` as the same account. It is not registered with
`-ReadOnlyData`.

Reload: save `cerp.yaml` or the exposure file; the service picks the change up within
`server.reload_poll_seconds` (default 5 s).

## Secrets

Token values and introspection credentials are read from environment variables named in `cerp.yaml`
(MPC001-056). On Linux put them in `/etc/cerp/cerp.env` (mode 0640, group `cerp`); on Windows set them with
`nssm set cerp AppEnvironmentExtra NAME=value`. Never put them in `cerp.yaml`.

## Acceptance (to do on real machines)

A fresh install on Linux and on Windows, from the packaged files, starts, answers `/readyz`, and is running
again after a reboot.
