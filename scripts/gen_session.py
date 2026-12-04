"""Generate a Pyrofork string session for PREMIUM_SESSION (the Telegram Premium account that uploads 2-4GB files).

    python scripts/gen_session.py

API_ID / API_HASH are read from the environment when set, otherwise asked for. With FF_SESSION_OUT=<file> the
session is written to that file (mode 600) instead of being printed - install.sh uses this.
© Nimesh Piyathissa
"""
import asyncio
import os

from pyrogram import Client


async def main() -> None:
    api_id = int(os.environ.get("API_ID", "").strip() or input("API_ID: ").strip())
    api_hash = os.environ.get("API_HASH", "").strip() or input("API_HASH: ").strip()
    out = os.environ.get("FF_SESSION_OUT", "").strip()
    async with Client("gen", api_id=api_id, api_hash=api_hash, in_memory=True) as app:
        me = await app.get_me()
        if not me.is_premium:
            print("WARNING: this account is not Telegram Premium - 4GB uploads will not work.")
        session = await app.export_session_string()
    if out:
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(session)
        print(f"Session for {me.first_name} saved.")
        return
    print("\nPREMIUM_SESSION=" + session)
    print("\nKeep this string secret: it gives full access to the account.")


if __name__ == "__main__":
    asyncio.run(main())
