# Global-sail — Guild Glory Telegram Bot

## Deploy on Railway

Create a Railway service from this GitHub repository and deploy it as a **Worker**.

Start command: `python guild_glory_sell.py`

### Required Railway variables
- `BOT_TOKEN`: a newly generated Telegram bot token from @BotFather
- `ADMIN_IDS`: Telegram numeric admin ID(s), comma-separated

### Optional Railway variables
- `GLORY_PRICE`: Glory service price in MMK (default: `110`; set this to your actual selling price)
- `FORCE_JOIN_CHANNEL`: optional channel username
- `DEFAULT_PHOTO_URL`: optional start-screen image URL

### Configure Myanmar payments
After the bot starts, open Telegram and send `/admin`.
Go to **Payment Settings** and set:
- KBZPay receiving phone number
- WavePay receiving phone number
- Optional payment QR image URL

Users choose KBZPay or WavePay, enter the amount paid, and submit the transaction reference. Admins must verify each payment manually and approve it before the user's wallet balance is credited. This bot does not automatically verify bank or wallet transfers.

The bot stores data in `premium_glory.db`. Attach a Railway persistent volume if user balances, orders, and payment records must survive redeploys.

Do not commit `.env` files, bot tokens, or payment credentials to GitHub. Railway reads environment variables from the service's **Variables** settings.
