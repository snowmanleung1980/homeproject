# mydownloder (Raspberry Pi / Thonny → WebDAV)

Saves `.torrent` files over **WebDAV** (no SMB).

Default folder URL: `http://192.168.1.180:5005/bt/Watch/123/`

## Synology WebDAV

1. Package Center → install **WebDAV Server** → enable HTTP (5005) and/or HTTPS (5006)
2. URL form: `http://NAS_IP:5005/<share>/<folders>/`

## On the Pi

```bash
cd ~/Desktop
# if using venv:
source venv/bin/activate   # or: source .venv/bin/activate
pip install requests beautifulsoup4 zendriver

# download latest scripts
curl -fsSL -o Down_Sukebei.py "https://raw.githubusercontent.com/snowmanleung1980/homeproject/cursor/torrent-scrapers-raspberry-pi-5b82/mydownloder/Down_Sukebei.py"
curl -fsSL -o Down_Onejav.py "https://raw.githubusercontent.com/snowmanleung1980/homeproject/cursor/torrent-scrapers-raspberry-pi-5b82/mydownloder/Down_Onejav.py"
```

Edit Settings at top of each script:

```python
WEBDAV_URL = "http://192.168.1.180:5005/bt/Watch/123/"
WEBDAV_USERNAME = "Snowman"
WEBDAV_PASSWORD = "your-password"
```

Test:

```bash
python Down_Sukebei.py --test-only
```
