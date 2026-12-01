"""Telegram video downloader for Thonny on Raspberry Pi or Windows.

Install the pyrogram package in Thonny, edit the settings below if needed,
and press Run. The first login asks for your phone number and Telegram code.
"""

import asyncio
import os
import re
import sys
from pathlib import Path

FS_ENCODING = sys.getfilesystemencoding() or "utf-8"

# Pyrogram 2.x expects an event loop to exist when it is imported.
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)

from pyrogram import Client
from pyrogram.errors import UserAlreadyParticipant


# ==================== Settings ====================
API_ID = 33560138
API_HASH = "96a5d1029788b160c541f9eb31acb303"
TARGET_LINK = "https://t.me/+fIdjZEtZXMc3NTY1"

# Raspberry Pi: /home/your_username/Downloads/Telegram
# Windows: C:\Users\your_username\Downloads\Telegram
DOWNLOAD_DIR = Path.home() / "Downloads" / "Telegram"
MESSAGE_LIMIT = 50

# Where the title text sits relative to its video in the channel:
# "before" = text is posted first, then the video
# "after"  = video is posted first, then the text
TITLE_POSITION = "before"
MAX_DISTANCE = 3

# Store the login session beside this script, not in Thonny's install folder.
SCRIPT_DIR = Path(__file__).resolve().parent
SESSION_NAME = "my_account_thonny"


def make_fs_safe(filename: str) -> str:
    """Replace characters the system filename encoding cannot store.

    With a UTF-8 locale this changes nothing, so Chinese names are kept.
    With latin-1/ASCII (Thonny started with LANG=C) it avoids a crash.
    """
    safe = filename.encode(FS_ENCODING, errors="replace").decode(FS_ENCODING)
    return safe.replace("?", "_")


def get_unique_filename(directory: Path, filename: str) -> str:
    """Add _1, _2, etc. if the destination filename already exists."""
    name, ext = os.path.splitext(filename)
    counter = 1
    unique_filename = filename

    while (directory / unique_filename).exists():
        unique_filename = f"{name}_{counter}{ext}"
        counter += 1

    return unique_filename


def clean_to_filename(raw_title):
    """Convert message text into a safe filename without a video extension."""
    if not raw_title:
        return None

    lines = [line.strip() for line in raw_title.strip().splitlines() if line.strip()]
    if not lines:
        return None

    title_line = None
    for line in lines:
        if re.fullmatch(r"(#\S+\s*)+", line):
            continue
        title_line = line
        break
    if title_line is None:
        title_line = lines[0]

    title_line = re.sub(
        r"\.(mp4|mkv|mov|avi|webm|flv|ts)$",
        "",
        title_line,
        flags=re.IGNORECASE,
    )
    safe_name = re.sub(r'[\\/*?:"<>|\x00-\x1f]', "", title_line).strip()

    if not safe_name:
        return None
    return safe_name[:150].strip()


def get_text(message):
    """Get a message's caption or text."""
    if message is None:
        return ""
    return (message.caption or message.text or "").strip()


def resolve_title(index, all_messages, used_message_ids):
    """Find a title from the video, its album, one neighbor side, or filename."""
    video_message = all_messages[index]

    # 1. The video's own caption.
    title = clean_to_filename(get_text(video_message))
    if title:
        return title

    # 2. A caption from the same album (media group).
    if video_message.media_group_id:
        for message in all_messages:
            if message.media_group_id == video_message.media_group_id:
                title = clean_to_filename(get_text(message))
                if title:
                    return title

    # 3. Search one direction only, and stop at the next video.
    step = 1 if TITLE_POSITION == "before" else -1
    for offset in range(1, MAX_DISTANCE + 1):
        neighbor_index = index + step * offset
        if not 0 <= neighbor_index < len(all_messages):
            break
        neighbor = all_messages[neighbor_index]
        if neighbor.video:
            break
        if neighbor.id in used_message_ids:
            break
        title = clean_to_filename(get_text(neighbor))
        if title:
            used_message_ids.add(neighbor.id)
            return title

    # 4. Original filename or default.
    fallback = (
        getattr(video_message.video, "file_name", None)
        or f"video_{video_message.id}"
    )
    return clean_to_filename(fallback) or f"video_{video_message.id}"


async def main():
    download_dir = DOWNLOAD_DIR.expanduser().resolve()
    download_dir.mkdir(parents=True, exist_ok=True)
    print(f"Download directory: {download_dir}\n")
    if FS_ENCODING.lower().replace("-", "") != "utf8":
        print(
            f"WARNING: filesystem encoding is {FS_ENCODING}, Chinese filenames "
            "will be replaced with '_'. Set the system locale to UTF-8 "
            "(sudo raspi-config > Localisation Options > Locale) and reboot.\n"
        )

    app = Client(
        SESSION_NAME,
        api_id=API_ID,
        api_hash=API_HASH,
        workdir=str(SCRIPT_DIR),
    )

    async with app:
        print("Getting Telegram chat information...")
        try:
            chat = await app.get_chat(TARGET_LINK)
        except Exception:
            try:
                chat = await app.join_chat(TARGET_LINK)
            except UserAlreadyParticipant:
                chat = await app.get_chat(TARGET_LINK)
            except Exception as exc:
                print(f"Unable to read or join the chat: {exc}")
                return

        print(f'Connected to "{chat.title}" (Chat ID: {chat.id}).')
        print(f"Scanning the latest {MESSAGE_LIMIT} messages for videos...")

        all_messages = []
        async for message in app.get_chat_history(chat.id, limit=MESSAGE_LIMIT):
            all_messages.append(message)

        video_count = 0
        used_message_ids = set()
        for index, message in enumerate(all_messages):
            if not message.video:
                continue

            video_count += 1
            safe_name = resolve_title(index, all_messages, used_message_ids)
            file_name = get_unique_filename(
                download_dir, make_fs_safe(f"{safe_name}.mp4")
            )
            full_save_path = download_dir / file_name

            print(f"Downloading video {video_count}: {file_name}")
            await message.download(file_name=str(full_save_path))
            print(f"Download complete: {file_name}\n")

        if video_count == 0:
            print("No videos were found in the scanned messages.")
        else:
            print(f"Finished. {video_count} video(s) were processed.")


if __name__ == "__main__":
    try:
        loop.run_until_complete(main())
    except KeyboardInterrupt:
        print("\nStopped by user.")

