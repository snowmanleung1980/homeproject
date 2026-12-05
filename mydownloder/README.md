# mydownloder (Raspberry Pi)

Torrent scrapers that save into your SMB watch folder:

`\\192.168.1.180\bt\Watch\123`

## Setup on the Pi

```bash
sudo apt update
sudo apt install -y python3-venv chromium-browser chromium-codecs-ffmpeg
# (on some Pi OS versions the package is just `chromium`)

cd mydownloder
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### SMB credentials (if the share is not guest-open)

```bash
export SMB_USERNAME='youruser'
export SMB_PASSWORD='yourpass'
# optional overrides:
# export SMB_UNC='\\\\192.168.1.180\\bt\\Watch\\123'
```

## Run

```bash
# defaults to smb://192.168.1.180/bt/Watch/123
python3 Down_Sukebei.py -s 1 -e 2
python3 Down_Onejav.py -s 1 -e 3

# explicit SMB target
python3 Down_Onejav.py -o 'smb://192.168.1.180/bt/Watch/123'

# or a CIFS mount instead of SMB protocol writes
python3 Down_Sukebei.py -o /mnt/bt/Watch/123
```

### OneJav Cloudflare

OneJav blocks plain `requests`. `Down_Onejav.py` launches Chromium via **zendriver**, waits for Cloudflare clearance, then captures `.torrent` bodies.

If headless fails on your Pi:

```bash
python3 Down_Onejav.py --headed -s 1 -e 1
# or without a desktop:
xvfb-run -a python3 Down_Onejav.py -s 1 -e 1
```

## Optional: mount the share with CIFS

```bash
sudo mkdir -p /mnt/bt
sudo mount -t cifs //192.168.1.180/bt /mnt/bt \
  -o username=YOURUSER,password=YOURPASS,uid=$(id -u),gid=$(id -g),iocharset=utf8
python3 Down_Sukebei.py -o /mnt/bt/Watch/123
```

## Cron example

```cron
0 3 * * * cd /home/pi/homeproject/mydownloder && . .venv/bin/activate && SMB_USERNAME=u SMB_PASSWORD=p python Down_Sukebei.py -s 1 -e 2 >> /tmp/sukebei.log 2>&1
30 3 * * * cd /home/pi/homeproject/mydownloder && . .venv/bin/activate && SMB_USERNAME=u SMB_PASSWORD=p xvfb-run -a python Down_Onejav.py -s 1 -e 5 >> /tmp/onejav.log 2>&1
```
