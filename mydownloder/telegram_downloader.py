import asyncio
import os
import re
import tkinter as tk
from tkinter import filedialog

# 1. 必須在 import pyrogram 之前建立並設定全域 Event Loop
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)

# 2. 匯入 Pyrogram 套件
from pyrogram import Client
from pyrogram.errors import UserAlreadyParticipant

API_ID = 33560138  # 你的 API ID
API_HASH = "96a5d1029788b160c541f9eb31acb303"  # 你的 API Hash

TARGET_LINK = "https://t.me/+fIdjZEtZXMc3NTY1"

app = Client("my_account", api_id=API_ID, api_hash=API_HASH)


def select_download_folder():
    """跳出視窗讓使用者選擇下載資料夾，預設為指定路徑"""
    default_dir = r"C:\Users\Snowman\Downloads\Telegram Desktop"

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    initial_dir = default_dir if os.path.exists(default_dir) else os.getcwd()

    selected_directory = filedialog.askdirectory(
        title="請選擇影片下載儲存資料夾", initialdir=initial_dir
    )

    root.destroy()

    if not selected_directory:
        print(f"⚠️ 未選擇資料夾，使用預設路徑：{default_dir}")
        selected_directory = default_dir

    return selected_directory


def get_unique_filename(directory, filename):
    """若檔名已存在，自動加上 _1, _2 序號避免覆蓋"""
    name, ext = os.path.splitext(filename)
    counter = 1
    unique_filename = filename
    full_path = os.path.join(directory, unique_filename)

    while os.path.exists(full_path):
        unique_filename = f"{name}_{counter}{ext}"
        full_path = os.path.join(directory, unique_filename)
        counter += 1

    return unique_filename


def clean_to_filename(raw_title):
    """把一段文字清成安全檔名：取第一行、去副檔名、去 hashtags 行、去非法字元"""
    if not raw_title:
        return None

    lines = [ln.strip() for ln in raw_title.strip().splitlines() if ln.strip()]
    if not lines:
        return None

    # 取第一個「不是純 hashtags」的行當標題
    title_line = None
    for ln in lines:
        # 若整行都是 #tag 開頭的 hashtags，就跳過
        if re.fullmatch(r"(#\S+\s*)+", ln):
            continue
        title_line = ln
        break
    if title_line is None:
        title_line = lines[0]

    # 去掉結尾既有影片副檔名，避免 .mp4.mp4
    title_line = re.sub(
        r"\.(mp4|mkv|mov|avi|webm|flv|ts)$", "", title_line, flags=re.IGNORECASE
    )

    # 清理 Windows 非法字元
    safe_name = re.sub(r'[\\/*?:"<>|]', "", title_line).strip()

    if not safe_name:
        return None

    return safe_name[:150].strip()


def get_text(msg):
    """取出訊息的文字內容（caption 或 text）"""
    if msg is None:
        return ""
    return (msg.caption or msg.text or "").strip()


def resolve_title(index, all_messages):
    """
    用「清單位置」而非 message id 來找標題，優先順序：
    1. 影片自身 caption
    2. 清單中相鄰、且非影片、且有文字的訊息（向前後各擴張最多 5 個位置）
    3. 影片內嵌檔名 / 預設
    """
    video_msg = all_messages[index]

    # 1. 影片自身 caption
    title = clean_to_filename(get_text(video_msg))
    if title:
        return title

    # 2. 依清單位置向外搜尋相鄰訊息
    n = len(all_messages)
    for offset in range(1, 6):
        for j in (index - offset, index + offset):
            if 0 <= j < n:
                neighbor = all_messages[j]
                # 跳過其它影片（那些是要下載的目標，caption 通常為空）
                if neighbor.video:
                    continue
                text = get_text(neighbor)
                if text:
                    title = clean_to_filename(text)
                    if title:
                        return title

    # 3. 退回內嵌檔名 / 預設
    fallback = getattr(video_msg.video, "file_name", None) or f"影片_{video_msg.id}"
    return clean_to_filename(fallback) or f"影片_{video_msg.id}"


async def main():
    download_dir = select_download_folder()
    os.makedirs(download_dir, exist_ok=True)
    print(f"📁 下載目標資料夾：{download_dir}\n")

    async with app:
        print("正在獲取頻道資訊...")
        try:
            chat = await app.get_chat(TARGET_LINK)
        except Exception:
            try:
                chat = await app.join_chat(TARGET_LINK)
            except UserAlreadyParticipant:
                chat = await app.get_chat(TARGET_LINK)
            except Exception as e:
                print(f"❌ 無法讀取或加入該頻道：{e}")
                return

        target_chat_id = chat.id
        print(
            f"✅ 成功連接「{chat.title}」(Chat ID: {target_chat_id})，開始掃描影片..."
        )

        # 先把最近 50 則訊息抓成清單（新到舊）
        all_messages = []
        async for message in app.get_chat_history(target_chat_id, limit=50):
            all_messages.append(message)

        # 逐一處理影片，用清單位置找標題
        for index, message in enumerate(all_messages):
            if message.video:
                safe_name = resolve_title(index, all_messages)
                base_file_name = f"{safe_name}.mp4"
                file_name = get_unique_filename(download_dir, base_file_name)
                full_save_path = os.path.join(download_dir, file_name)

                print(f"找到影片，開始下載: {file_name}")

                await message.download(file_name=full_save_path)
                print(f"✅ 下載完成: {file_name}\n")

        print("所有影片已下載完成！程式自動結束。")


if __name__ == "__main__":
    loop.run_until_complete(main())