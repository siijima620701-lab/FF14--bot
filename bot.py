import os
from datetime import datetime, timezone, timedelta

import discord
import gspread
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials


# =========================
# 環境変数読み込み
# =========================
load_dotenv()

TOKEN = os.getenv("DISCORD_BOT_TOKEN")
TARGET_VC_ID_RAW = os.getenv("TARGET_VC_ID")
MIN_SECONDS = int(os.getenv("MINUTES_REQUIRED", "5")) * 60
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID")
WORKSHEET_NAME = os.getenv("WORKSHEET_NAME", "Sheet1")
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")

JST = timezone(timedelta(hours=9))

if not TOKEN:
    raise RuntimeError("DISCORD_BOT_TOKEN が .env から読めていません")

if not TARGET_VC_ID_RAW:
    raise RuntimeError("TARGET_VC_ID が .env から読めていません")

if not SPREADSHEET_ID:
    raise RuntimeError("SPREADSHEET_ID が .env から読めていません")

TARGET_VC_ID = int(TARGET_VC_ID_RAW)


# =========================
# Google Sheets 接続
# =========================
def get_worksheet():
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]

    creds = Credentials.from_service_account_file(
        GOOGLE_SERVICE_ACCOUNT_FILE,
        scopes=scopes
    )

    gc = gspread.authorize(creds)
    sh = gc.open_by_key(SPREADSHEET_ID)
    return sh.worksheet(WORKSHEET_NAME)


worksheet = get_worksheet()


# =========================
# Discord 設定
# =========================
intents = discord.Intents.default()
intents.voice_states = True
intents.guilds = True

client = discord.Client(intents=intents)


# =========================
# メモリ上の状態
# =========================
# 入室時刻保存
join_times = {}

# 同じ日付で2回以上出席処理しない
attended_today = set()


# =========================
# ユーティリティ
# =========================
def format_jst(dt_utc: datetime) -> str:
    return dt_utc.astimezone(JST).strftime("%Y/%m/%d %H:%M:%S")


def date_key_jst(dt_utc: datetime) -> str:
    return dt_utc.astimezone(JST).strftime("%Y-%m-%d")


def find_row_by_name(name: str):
    values = worksheet.col_values(1)  # A列
    for i, cell_value in enumerate(values, start=1):
        if cell_value.strip() == name.strip():
            return i
    return None


def update_member_attendance(user_name: str, checked_at: datetime):
    row = find_row_by_name(user_name)

    if row is None:
        print(f"NOT FOUND IN SHEET: {user_name}")
        return False

    checked_at_text = format_jst(checked_at)

    try:
        worksheet.update(
            f"B{row}:D{row}",
            [[True, checked_at_text, f"=NOW()-C{row}"]],
            value_input_option="USER_ENTERED"
        )
        print(f"UPDATED SHEET: row={row}, user={user_name}, checked_at={checked_at_text}")
        return True

    except Exception as e:
        print(f"SHEET UPDATE ERROR: {e}")
        return False


# =========================
# Discord イベント
# =========================
@client.event
async def on_ready():
    print(f"READY: {client.user}")
    print(f"WATCHING VC ID: {TARGET_VC_ID}")
    print(f"MINUTES REQUIRED: {MIN_SECONDS // 60}")
    print("SHEETS: CONNECTED")


@client.event
async def on_voice_state_update(member, before, after):
    if member.bot:
        return

    before_id = before.channel.id if before.channel else None
    after_id = after.channel.id if after.channel else None
    now = datetime.now(timezone.utc)

    entered_target = (after_id == TARGET_VC_ID and before_id != TARGET_VC_ID)
    left_target = (before_id == TARGET_VC_ID and after_id != TARGET_VC_ID)

    if entered_target:
        join_times[member.id] = now
        print(f"JOIN: {member.display_name}")
        return

    if left_target:
        joined = join_times.pop(member.id, None)

        if joined is None:
            print(f"LEAVE WITHOUT JOIN TIME: {member.display_name}")
            return

        stayed = (now - joined).total_seconds()
        print(f"LEAVE: {member.display_name} {stayed:.1f}s")

        day_key = (member.id, date_key_jst(now))

        if stayed >= MIN_SECONDS and day_key not in attended_today:
            attended_today.add(day_key)
            print(f"ATTEND: {member.display_name}")

            ok = update_member_attendance(
                user_name=member.display_name,
                checked_at=now,
            )
            print(f"UPDATE RESULT: {ok}")

        elif day_key in attended_today:
            print(f"ALREADY ATTENDED TODAY: {member.display_name}")

        else:
            print(f"LESS THAN REQUIRED: {member.display_name} ({stayed:.1f}s)")


# =========================
# 実行
# =========================
client.run(TOKEN)