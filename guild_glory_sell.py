import asyncio
import os
import logging

from telethon import TelegramClient, errors, events
from telethon.sessions import StringSession
from telethon.tl.functions.messages import SendReactionRequest
from telethon.tl.types import ReactionEmoji

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("reaction-bot")

API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("TELETHON_SESSION", "").strip()
REACTION = os.getenv("REACTION_EMOJI", "🦄").strip() or "🦄"

if not API_ID or not API_HASH or not SESSION_STRING:
    raise RuntimeError(
        "Missing Railway Variables: API_ID, API_HASH, and TELETHON_SESSION "
        "(Telethon StringSession)."
    )

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)


@client.on(events.NewMessage(incoming=True))
async def react_to_message(event):
    if not event.message or event.message.action:
        return

    try:
        await client(
            SendReactionRequest(
                peer=event.chat_id,
                msg_id=event.message.id,
                reaction=[ReactionEmoji(emoticon=REACTION)],
            )
        )
        log.info("Reacted %s to message %s in chat %s", REACTION, event.message.id, event.chat_id)
    except errors.FloodWaitError as exc:
        log.warning("Telegram rate limit; waiting %s seconds", exc.seconds)
        await asyncio.sleep(exc.seconds)
        try:
            await client(
                SendReactionRequest(
                    peer=event.chat_id,
                    msg_id=event.message.id,
                    reaction=[ReactionEmoji(emoticon=REACTION)],
                )
            )
        except Exception:
            log.exception("Reaction retry failed")
    except errors.ChatWriteForbiddenError:
        log.info("Cannot react in chat %s; skipping", event.chat_id)
    except Exception:
        log.exception("Failed to react in chat %s", event.chat_id)


async def main():
    await client.start()
    me = await client.get_me()
    log.info("Signed in as %s (%s); listening for incoming messages", me.first_name, me.id)
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
