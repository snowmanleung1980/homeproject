# mydownloder (Raspberry Pi / Thonny → SMB)

`Down_Sukebei.py` and `Down_Onejav.py` are **single-file** scripts (no `storage` import), so Thonny’s Run works.

Default save path: `\\192.168.1.180\bt\Watch\123`

## Thonny setup

1. Open the `.py` file in Thonny  
2. **Tools → Manage packages** install:
   - Sukebei: `requests`, `beautifulsoup4`, `smbprotocol`
   - OneJav: `smbprotocol`, `zendriver` (+ system Chromium)
3. Edit the **Settings** block at the top (`SMB_USERNAME`, `SMB_PASSWORD`, pages, …)  
4. Press **Run**

OneJav also needs Chromium on the Pi:

```bash
sudo apt install -y chromium-browser
# if headless CF fails:
sudo apt install -y xvfb
```

## CLI (optional)

```bash
python3 Down_Sukebei.py --smb-test-only --smb-user USER --smb-password PASS
python3 Down_Sukebei.py -s 1 -e 2 --smb-user USER --smb-password PASS
python3 Down_Onejav.py -s 1 -e 3 --smb-user USER --smb-password PASS
```

`storage.py` is optional shared helpers only; the Down_*.py files do not need it.
