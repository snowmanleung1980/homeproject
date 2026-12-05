# mydownloder (Raspberry Pi → SMB)

Both scrapers **connect to SMB first**, then save `.torrent` files into:

`\\192.168.1.180\bt\Watch\123`

## Setup

```bash
sudo apt update
sudo apt install -y python3-venv chromium-browser   # or: chromium
cd mydownloder
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## SMB (built into Down_*.py)

Edit constants at the top of each script, **or** pass flags:

```bash
# test SMB only (no download)
python3 Down_Sukebei.py --smb-test-only --smb-user YOURUSER --smb-password YOURPASS
python3 Down_Onejav.py  --smb-test-only --smb-user YOURUSER --smb-password YOURPASS

# full run (default UNC)
python3 Down_Sukebei.py -s 1 -e 2 --smb-user YOURUSER --smb-password YOURPASS
python3 Down_Onejav.py  -s 1 -e 3 --smb-user YOURUSER --smb-password YOURPASS

# or env vars
export SMB_USERNAME=YOURUSER
export SMB_PASSWORD=YOURPASS
python3 Down_Sukebei.py -s 1 -e 2
```

Useful flags (both scripts):

| Flag | Meaning |
|------|---------|
| `--smb-host` | default `192.168.1.180` |
| `--smb-share` | default `bt` |
| `--smb-dir` | default `Watch\123` |
| `--smb-user` / `--smb-password` | NAS credentials |
| `-o` | local path **or** full UNC / `smb://...` |
| `--smb-test-only` | connect + list folder, then exit |

## OneJav Cloudflare

Uses Chromium via `zendriver`. If headless fails:

```bash
xvfb-run -a python3 Down_Onejav.py -s 1 -e 3 --smb-user u --smb-password p
# or
python3 Down_Onejav.py --headed -s 1 -e 1 --smb-user u --smb-password p
```
