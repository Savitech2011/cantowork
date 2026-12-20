---
name: windows-troubleshooting
description: Diagnose a slow, full, crashing or misbehaving Windows PC — disk space, CPU/memory hogs, startup apps, network, event logs — safely.
---

# Windows troubleshooting

Read-only checks first. Anything that deletes, uninstalls, changes services or the
registry needs the user's explicit OK (the workbench will ask anyway).

## Slow or hot
```powershell
Get-Process | Sort-Object CPU -Descending | Select-Object -First 15 Name, Id, CPU, @{n='MB';e={[int]($_.WorkingSet64/1MB)}}
Get-CimInstance Win32_OperatingSystem | Select-Object @{n='FreeRAM_GB';e={[math]::Round($_.FreePhysicalMemory/1MB,1)}}, @{n='TotalRAM_GB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,1)}}
Get-CimInstance Win32_StartupCommand | Select-Object Name, Command, Location
```

## Disk full
```powershell
Get-PSDrive -PSProvider FileSystem | Select-Object Name, @{n='FreeGB';e={[math]::Round($_.Free/1GB,1)}}, @{n='UsedGB';e={[math]::Round($_.Used/1GB,1)}}
```
Biggest folders under a path (`run_python` is faster for deep trees):
```python
import os
def size(p):
    t = 0
    for r, _, fs in os.walk(p, onerror=lambda e: None):
        for f in fs:
            try: t += os.path.getsize(os.path.join(r, f))
            except OSError: pass
    return t
base = os.path.expanduser("~")
rows = sorted(((size(os.path.join(base, d)), d) for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))), reverse=True)
for s, d in rows[:15]: print(f"{s/1e9:7.2f} GB  {d}")
```
Usual safe wins (ask first): empty Downloads leftovers, `%TEMP%`, old installers,
Recycle Bin, `cleanmgr`, and "Storage Sense".

## Crashes and errors
```powershell
Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2; StartTime=(Get-Date).AddDays(-3)} -MaxEvents 30 | Format-Table TimeCreated, ProviderName, Id, Message -Wrap
Get-WinEvent -FilterHashtable @{LogName='Application'; Level=2; StartTime=(Get-Date).AddDays(-3)} -MaxEvents 30 | Format-Table TimeCreated, ProviderName, Message -Wrap
```
System file check (needs an admin shell — give the user the command): `sfc /scannow`.

## Network
```powershell
Test-NetConnection 1.1.1.1; Test-NetConnection google.com -Port 443
Resolve-DnsName google.com
Get-NetAdapter | Select-Object Name, Status, LinkSpeed
ipconfig /all
```
Fixes to suggest (user runs them): `ipconfig /flushdns`, restart the adapter or router.

## Report
What you checked, what you found (with numbers), the likely cause, and the
recommended fix — clearly separating what you did from what the user should approve.
