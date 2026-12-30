# Genesis timer

The existing Apps Script project uses one watchdogTick trigger every ten minutes in Asia/Dhaka. Keep the existing GENESIS_EVE_DISPATCH_TOKEN property name for compatibility. Only Genesis Actions read/write is needed. Never commit the value or copy it into Actions secrets.

The timer skips active or recently successful runs. Each workflow is checked independently. Inspect Apps Script Executions and the GitHub runs for self-heal.yml and nexus-genesis-autonomy-watchdog.yml. The installer and removal functions retain their legacy names. Do not reinstall a working trigger.

For rollback, restore the previous script revision from project history only after reviewing its peer targets. The standalone setup leaves the old peer workflows disabled.
