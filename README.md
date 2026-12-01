# Global-sail — Guild Glory Telegram Bot

## Deploy on Railway

Create a Railway service from this GitHub repository and deploy it as a **Worker**.

Start command: `python guild_glory_sell.py`

### Required environment variables
- `BOT_TOKEN`: a newly generated Telegram bot token from @BotFather
- `ADMIN_IDS`: Telegram numeric admin ID(s), comma-separated

### Optional environment variables
- `GLORY_PRICE` (default `110`)
- `UPI_ID` (default empty)
- `FORCE_JOIN_CHANNEL` (default empty)
- `DEFAULT_PHOTO_URL`

The bot stores data in `premium_glory.db`. Attach a Railway persistent volume and set the database path to that mount if data must survive redeploys.

The old embedded bot token and UPI default were removed from the Python source. Do not commit credentials.