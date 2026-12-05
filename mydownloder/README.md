# mydownloder

Scripts for downloading `.torrent` files on a **Raspberry Pi** (Linux).

## Setup (Raspberry Pi / Termux → Pi)

```bash
cd mydownloder
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Default save location: `~/Downloads/torrent`  
Override with env var `TORRENT_DOWNLOAD_DIR` or `-o /path/to/dir`.

## Scripts

### `Down_Sukebei.py`

Scrapes sukebei.nyaa.si (seeders desc) and downloads `.torrent` files.

```bash
python3 Down_Sukebei.py                 # pages 1–2
python3 Down_Sukebei.py -s 1 -e 5
python3 Down_Sukebei.py -o ~/torrents
```

### `Down_Onejav.py`

Scrapes onejav.com `/new` pages and downloads matching torrents.

```bash
python3 Down_Onejav.py                  # pages 1–10
python3 Down_Onejav.py -s 1 -e 3
python3 Down_Onejav.py -o ~/torrents
```

### Optional cron (Pi)

```cron
0 3 * * * cd /home/pi/homeproject/mydownloder && .venv/bin/python Down_Sukebei.py -s 1 -e 2 >> /tmp/sukebei.log 2>&1
0 4 * * * cd /home/pi/homeproject/mydownloder && .venv/bin/python Down_Onejav.py -s 1 -e 5 >> /tmp/onejav.log 2>&1
```

## Changes from Termux versions

| Termux (phone)              | Raspberry Pi                         |
|-----------------------------|--------------------------------------|
| `/sdcard/Download/torrent`  | `~/Downloads/torrent`                |
| `termux-setup-storage` msg  | removed                              |
| fixed page range in code    | `-s` / `-e` CLI args                 |
| no skip of existing files   | skips files that already exist       |
