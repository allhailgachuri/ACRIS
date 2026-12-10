"""Restore an encrypted ACRIS backup (run with the app STOPPED):  python restore_backup.py backups/acris_YYYYmmddTHHMMSS.bak
The ACRIS_SECRET / ACRIS_DATA_KEY used for the backup must be the same as now. Replaces all tables."""
import sys
import ops

if len(sys.argv) != 2:
    sys.exit(__doc__)
print("Restored rows:", ops.restore_backup(sys.argv[1]))
