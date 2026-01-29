import asyncio
import os
import uuid
import time
import re
from typing import Dict, Optional

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= CONFIG =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
CRYPTOBOT_TOKEN = os.getenv("CRYPTOBOT_TOKEN")

CRYPTOBOT_API = "https://pay.crypt.bot/api"

# ✅ Force channel join (set these in Railway Variables)
REQUIRED_CHANNEL_1 = os.getenv("REQUIRED_CHANNEL_1", "")
CHANNEL_1_LINK = os.getenv("CHANNEL_1_LINK", "")

REQUIRED_CHANNEL_2 = os.getenv("REQUIRED_CHANNEL_2", "")
CHANNEL_2_LINK = os.getenv("CHANNEL_2_LINK", "")

# ================= PRODUCTS =================
PRODUCTS = {
    "promo_canva": {
        "name": "Canva Pro – 1 Month (FREE)",
        "amount": "0",
        "asset": "FREE",
        "description": "🎁 <b>Canva Pro – 1 Month (Free Promo)</b>\n\n"
                       "⏳ <b>Validity:</b> 1 Month\n"
                       "👥 <b>Type:</b> Business Team Invite\n\n"
                       "⚠️ <b>Important:</b>\n"
                       "• Limited to <b>100 users only</b>\n"
                       "• <b>One per user</b>\n"
                       "• Manual approval\n"
                       "• First come, first served\n\n"
                       "📩 <b>How to get:</b>\n"
                       "Click <b>Claim</b> and admin will invite your email (only gmail allowed).\n\n"
                       "🚫 No reselling • No multiple accounts"
    },

    "promo_adobe": {
        "name": "Adobe Creative Cloud – All Apps (FREE)",
        "amount": "0",
        "asset": "FREE",
        "description": "🎁 <b>Adobe Creative Cloud – All Apps (Free Promo)</b>\n\n"
                       "⏳ <b>Validity:</b> 20 Days\n"
                       "📩 <b>Activation:</b> Invite will be sent to your Gmail\n\n"
                       "⚠️ <b>Important:</b>\n"
                       "• Limited slots\n"
                       "• One per user\n"
                       "• Manual approval\n\n"
                       "✅ After verification, send your Gmail here."
    },

    "p1": {
        "name": "Linkedin Premium",
        "amount": "4.99",
        "asset": "USDT",
        "description": "💼 <b>LinkedIn Premium – Career Plan</b>\n\n"
                       "📌 <b>Plan:</b> Premium Career\n"
                       "⏳ <b>Validity:</b> 3 Months\n\n"
                       "🔗 <b>Activation:</b>\n"
                       "After purchase, a redeem link will be sent to you. You can activate the plan yourself on LinkedIn. "
                       "During activation, LinkedIn may ask for a card or payment method for verification, similar to a free trial.\n"
                       "✅ No charges are made during the validity period."
    },

    "p2": {
        "name": "Canva Pro",
        "amount": "3.99",
        "asset": "USDT",
        "description": "🎨 <b>Plan:</b> Canva Pro\n"
                       "💰 <b>Price:</b> $3.99\n"
                       "⏳ <b>Validity:</b> 1 Year\n"
                       "📩 <b>Activation:</b> After payment, admin will contact you\n"
                       "✉️ <b>Email:</b> Share the email where you want activation\n"
                       "🔗 <b>Access:</b> Admin will send an invite to your email\n"
                       "✅ <b>Activation:</b> Accept the invite to complete activation"
    },

    "p3": {
        "name": "Azure $100 Credits",
        "amount": "8.99",
        "asset": "USDT",
        "description": "☁️ <b>Microsoft Azure – $100 Credits</b>\n\n"
                       "💳 <b>Credits:</b> $100\n"
                       "💵 <b>Price:</b> $8.99\n\n"
                       "🔗 <b>Activation:</b>\n"
                       "Credits will be activated on <b>your Gmail account</b>.\n\n"
                       "✅ Activation done after payment confirmation."
    },

    "p4": {
        "name": "Adobe Creative Cloud",
        "amount": "4.99",
        "asset": "USDT",
        "description": "🎨 <b>Adobe Creative Cloud – All Apps</b>\n\n"
                       "📌 <b>Plan:</b> All Apps\n"
                       "⏳ <b>Validity:</b> 4 Months\n"
                       "💵 <b>Price:</b> $4.99\n\n"
                       "🔐 <b>Activation:</b>\n"
                       "A <b>new email and password</b> will be provided with the plan already activated.\n\n"
                       "✅ Ready to use\n"
                       "⚠️ Login details will be delivered after payment confirmation."
    }
}

# order_id -> order data (in-memory)
ORDERS: Dict[str, dict] = {}

# ================= HELPERS =================
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@gmail\.com$", re.IGNORECASE)

def has_user_claimed_any_promo(user_id: int) -> bool:
    """
    Block user if they claimed ANY promo (Canva OR Adobe).
    """
    blocked_statuses = {"promo_requested", "promo_gmail_received", "promo_delivered"}
    promo_ids = {"promo_canva", "promo_adobe"}

    for o in ORDERS.values():
        if o.get("user_id") == user_id and o.get("product_id") in promo_ids:
            if o.get("status") in blocked_statuses:
                return True
    return False


async def has_joined_all_channels(bot: Bot, user_id: int) -> bool:
    channels = [REQUIRED_CHANNEL_1, REQUIRED_CHANNEL_2]
    for ch in channels:
        if not ch:
            continue
        try:
            member = await bot.get_chat_member(ch, user_id)
            if member.status not in ("creator", "administrator", "member", "restricted"):
                return False
        except Exception:
            return False
    return True

# ================= CRYPTOBOT =================
async def create_invoice(order_id: str, product: dict):
    if not CRYPTOBOT_TOKEN:
        raise RuntimeError("CRYPTOBOT_TOKEN is missing")

    headers = {"Crypto-Pay-API-Token": CRYPTOBOT_TOKEN}
    payload = {
        "asset": product["asset"],
        "amount": product["amount"],
        "description": f"{product['name']} | Order {order_id}",
        "payload": order_id
    }

    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(f"{CRYPTOBOT_API}/createInvoice", json=payload, headers=headers)
        r.raise_for_status()
        data = r.json()
        if "result" not in data:
            raise RuntimeError(f"Unexpected response: {data}")
        return data["result"]

async def get_invoice(invoice_id: int):
    if not CRYPTOBOT_TOKEN:
        raise RuntimeError("CRYPTOBOT_TOKEN is missing")

    headers = {"Crypto-Pay-API-Token": CRYPTOBOT_TOKEN}
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(
            f"{CRYPTOBOT_API}/getInvoices",
            headers=headers,
            params={"invoice_ids": invoice_id}
        )
        r.raise_for_status()
        data = r.json()
        items = data.get("result", {}).get("items", [])
        return items[0] if items else None

# ================= TELEGRAM BOT =================
dp = Dispatcher()
bot_global: Optional[Bot] = None

def products_kb():
    kb = InlineKeyboardBuilder()
    for pid, p in PRODUCTS.items():
        if pid in ("promo_canva", "promo_adobe"):
            kb.button(text=f"🎁 Claim {p['name']}", callback_data=f"buy:{pid}")
        else:
            kb.button(text=f"🛒 Buy {p['name']} — {p['amount']} {p['asset']}", callback_data=f"buy:{pid}")
        kb.button(text=f"ℹ️ {p['name']} details", callback_data=f"details:{pid}")
    kb.adjust(1, 1)
    return kb.as_markup()

def back_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅ Back", callback_data="back:main")
    kb.adjust(1)
    return kb.as_markup()

def admin_kb(order_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Mark Delivered", callback_data=f"delivered:{order_id}")
    kb.button(text="❌ Reject", callback_data=f"rejected:{order_id}")
    kb.adjust(2)
    return kb.as_markup()

def buy_screen_kb(order_id: str, pay_url: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="💳 Pay Now", url=pay_url)
    kb.button(text="✅ I paid", callback_data=f"paid:{order_id}")
    kb.button(text="⬅ Back", callback_data="back:main")
    kb.adjust(1, 1, 1)
    return kb.as_markup()

def join_channel_kb(promo_id: str):
    kb = InlineKeyboardBuilder()
    if CHANNEL_1_LINK:
        kb.button(text="📢 Join Channel 1", url=CHANNEL_1_LINK)
    if CHANNEL_2_LINK:
        kb.button(text="📢 Join Channel 2", url=CHANNEL_2_LINK)
    kb.button(text="✅ I Joined Both", callback_data=f"checkjoin:{promo_id}")
    kb.button(text="⬅ Back", callback_data="back:main")
    kb.adjust(1, 1, 1, 1)
    return kb.as_markup()

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer("🛒 <b>Choose a product:</b>", reply_markup=products_kb(), parse_mode="HTML")

@dp.message(Command("msg"))
async def admin_msg(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Usage:\n/msg <user_id> <message>")
        return

    user_id = int(parts[1])
    text = parts[2]
    try:
        await bot_global.send_message(user_id, text)
        await message.answer("✅ Sent.")
    except Exception as e:
        await message.answer(f"❌ Failed: {e}")

@dp.callback_query(F.data == "back:main")
async def back_main(callback: CallbackQuery):
    await callback.message.edit_text(
        "🛒 <b>Choose a product:</b>",
        reply_markup=products_kb(),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("details:"))
async def details(callback: CallbackQuery):
    pid = callback.data.split(":", 1)[1]
    p = PRODUCTS.get(pid)
    if not p:
        await callback.answer("Product not found", show_alert=True)
        return

    text = (
        f"ℹ️ <b>{p['name']}</b>\n"
        f"💵 <b>Price:</b> {p['amount']} {p['asset']}\n\n"
        f"{p.get('description', 'No details added.')}"
    )

    await callback.message.edit_text(
        text,
        reply_markup=back_kb(),
        parse_mode="HTML",
        disable_web_page_preview=True
    )
    await callback.answer()

# ✅ Generic Join check callback for BOTH Canva + Adobe
@dp.callback_query(F.data.startswith("checkjoin:"))
async def check_join(callback: CallbackQuery):
    promo_id = callback.data.split(":", 1)[1]  # promo_canva or promo_adobe

    if promo_id not in ("promo_canva", "promo_adobe"):
        await callback.answer("Invalid promo.", show_alert=True)
        return

    joined = await has_joined_all_channels(bot_global, callback.from_user.id)
    if not joined:
        await callback.answer("❌ Please join both channels first.", show_alert=True)
        return

    if has_user_claimed_any_promo(callback.from_user.id):
        await callback.message.edit_text(
            "✅ <b>You have already claimed a FREE giveaway.</b>\n\n"
            "If you already sent your Gmail, please wait.\n"
            "If not, send your Gmail here now (only Gmail).",
            reply_markup=back_kb(),
            parse_mode="HTML"
        )
        await callback.answer()
        return

    order_id = str(uuid.uuid4())[:10]
    ORDERS[order_id] = {
        "order_id": order_id,
        "user_id": callback.from_user.id,
        "username": callback.from_user.username,
        "product_id": promo_id,
        "status": "promo_requested",
        "created_at": int(time.time()),
    }

    promo_name = PRODUCTS[promo_id]["name"]

    await callback.message.edit_text(
        f"🎁 <b>{promo_name}</b>\n\n"
        "✅ Your request has been received.\n\n"
        "📩 <b>Please send your Gmail here</b> (<b>only GMAIL allowed</b>).\n\n"
        "⏳ Please wait.",
        reply_markup=back_kb(),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )

    await bot_global.send_message(
        ADMIN_ID,
        "🎁 FREE PROMO REQUEST\n"
        f"🧾 Order: {order_id}\n"
        f"📦 Product: {promo_name}\n"
        f"👤 User ID: {callback.from_user.id}\n"
        f"👤 Username: @{callback.from_user.username}\n\n"
        "👉 Wait for Gmail and send invite manually."
    )

    await callback.answer("✅ Verified! Now send your Gmail.")

@dp.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery):
    try:
        pid = callback.data.split(":", 1)[1]

        # ===== FREE PROMOS (Canva + Adobe) =====
        if pid in ("promo_canva", "promo_adobe"):

            if has_user_claimed_any_promo(callback.from_user.id):
                await callback.message.edit_text(
                    "⚠️ <b>You’ve already claimed a FREE giveaway.</b>\n\n"
                    "✅ Each user can claim <b>only one</b> free offer (Canva or Adobe).\n\n"
                    "💙 Stay tuned for more giveaways!\n"
                    "✨ Meanwhile, check out our premium subscriptions at the best prices.",
                    reply_markup=back_kb(),
                    parse_mode="HTML"
                )
                await callback.answer()
                return

            joined = await has_joined_all_channels(bot_global, callback.from_user.id)
            if not joined:
                await callback.message.edit_text(
                    "🔒 <b>Please join BOTH channels to claim this free access.</b>\n\n"
                    "1️⃣ Join both channels\n"
                    "2️⃣ Come back and click <b>I Joined Both</b>\n\n"
                    "✅ After verification, you can send your Gmail.",
                    reply_markup=join_channel_kb(pid),
                    parse_mode="HTML"
                )
                await callback.answer()
                return

            promo_name = PRODUCTS[pid]["name"]

            order_id = str(uuid.uuid4())[:10]
            ORDERS[order_id] = {
                "order_id": order_id,
                "user_id": callback.from_user.id,
                "username": callback.from_user.username,
                "product_id": pid,
                "status": "promo_requested",
                "created_at": int(time.time())
            }

            await callback.message.edit_text(
                f"🎁 <b>{promo_name}</b>\n\n"
                "✅ Your request has been received.\n\n"
                "📩 <b>Please send your Gmail here</b> (<b>only GMAIL allowed</b>).\n\n"
                "⏳ Please wait.",
                reply_markup=back_kb(),
                parse_mode="HTML",
                disable_web_page_preview=True
            )

            await bot_global.send_message(
                ADMIN_ID,
                "🎁 FREE PROMO REQUEST\n"
                f"🧾 Order: {order_id}\n"
                f"📦 Product: {promo_name}\n"
                f"👤 User ID: {callback.from_user.id}\n"
                f"👤 Username: @{callback.from_user.username}\n\n"
                "👉 Wait for Gmail and send invite manually."
            )

            await callback.answer()
            return

        # ===== PAID PRODUCTS FLOW =====
        product = PRODUCTS[pid]

        order_id = str(uuid.uuid4())[:10]
        ORDERS[order_id] = {
            "order_id": order_id,
            "user_id": callback.from_user.id,
            "username": callback.from_user.username,
            "product_id": pid,
            "status": "invoice_created",
            "created_at": int(time.time()),
            "paid_clicked": False
        }

        invoice = await create_invoice(order_id, product)

        ORDERS[order_id]["invoice_id"] = invoice["invoice_id"]
        ORDERS[order_id]["status"] = "waiting_payment"

        await callback.message.edit_text(
            f"🧾 <b>Order ID:</b> {order_id}\n"
            f"📦 <b>Product:</b> {product['name']}\n"
            f"💵 <b>Amount:</b> {product['amount']} {product['asset']}\n\n"
            "Tap <b>Pay Now</b> to pay.\n"
            "⏳ Payment is verified automatically.\n"
            "✅ You may click <b>I paid</b> to notify admin.",
            reply_markup=buy_screen_kb(order_id, invoice["pay_url"]),
            parse_mode="HTML",
            disable_web_page_preview=True
        )

        await callback.answer()

    except Exception as e:
        print("BUY ERROR:", e)
        await callback.answer()
        await callback.message.edit_text(
            "❌ <b>Payment system error.</b>\nTry again later.",
            reply_markup=back_kb(),
            parse_mode="HTML"
        )

@dp.callback_query(F.data.startswith("paid:"))
async def user_claim_paid(callback: CallbackQuery):
    order_id = callback.data.split(":", 1)[1]
    order = ORDERS.get(order_id)

    if not order:
        await callback.answer("Order not found", show_alert=True)
        return

    if order.get("paid_clicked"):
        await callback.answer("Already noted ✅")
        return

    order["paid_clicked"] = True
    product = PRODUCTS[order["product_id"]]

    text = (
        f"🧾 <b>Order ID:</b> {order_id}\n"
        f"📦 <b>Product:</b> {product['name']}\n"
        f"💵 <b>Amount:</b> {product['amount']} {product['asset']}\n\n"
        "⏳ <b>Payment noted.</b>\n"
        "We are verifying your payment.\n"
        "You will be notified once it is confirmed."
    )

    await callback.message.edit_text(
        text,
        reply_markup=back_kb(),
        parse_mode="HTML",
        disable_web_page_preview=True
    )

    await bot_global.send_message(
        ADMIN_ID,
        "⚠️ USER CLICKED 'I PAID'\n"
        f"🧾 Order: {order_id}\n"
        f"👤 User: @{order.get('username')} ({order['user_id']})\n"
        f"📦 Product: {product['name']}\n\n"
        "👉 Please verify payment in CryptoBot."
    )

    await callback.answer("Payment noted. We are checking.")

@dp.callback_query(F.data.startswith(("delivered:", "rejected:")))
async def admin_action(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Not allowed", show_alert=True)
        return

    action, order_id = callback.data.split(":", 1)
    order = ORDERS.get(order_id)
    if not order:
        await callback.answer("Order not found", show_alert=True)
        return

    if action == "delivered":
        # ✅ Mark promos separately (so promo_delivered exists)
        if order.get("product_id") in ("promo_canva", "promo_adobe"):
            order["status"] = "promo_delivered"
        else:
            order["status"] = "delivered"

        await callback.message.edit_text(callback.message.text + "\n\n✅ Delivered")
        await bot_global.send_message(order["user_id"], f"✅ Order {order_id} delivered. Check your messages.")
    else:
        order["status"] = "rejected"
        await callback.message.edit_text(callback.message.text + "\n\n❌ Rejected")
        await bot_global.send_message(order["user_id"], f"❌ Order {order_id} rejected. Contact support.")

    await callback.answer()

@dp.message(Command("orders"))
async def orders_cmd(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    if not ORDERS:
        await message.answer("No orders yet.")
        return

    lines = [
        f"{o['order_id']} — {o['status']} — {PRODUCTS[o['product_id']]['name']}"
        for o in list(ORDERS.values())[-20:]
    ]
    await message.answer("Recent orders:\n" + "\n".join(lines))

# ===== Capture Gmail for promo (allow resending if typo) =====
@dp.message()
async def capture_promo_gmail(message: Message):
    if message.from_user.id == ADMIN_ID:
        return

    text = (message.text or "").strip()
    if not EMAIL_RE.match(text):
        return

    # find latest promo request (either promo_canva or promo_adobe)
    latest_order_id = None
    latest_time = -1

    allowed_statuses = {"promo_requested", "promo_gmail_received"}

    for oid, o in ORDERS.items():
        if o.get("user_id") == message.from_user.id and o.get("product_id") in ("promo_canva", "promo_adobe"):
            if o.get("status") in allowed_statuses and o.get("created_at", 0) > latest_time:
                latest_time = o.get("created_at", 0)
                latest_order_id = oid

    if not latest_order_id:
        await message.reply(
            "⚠️ You don't have an active FREE promo request right now.\n\n"
            "✨ Please click a promo and complete the join verification first."
        )
        return

    ORDERS[latest_order_id]["gmail"] = text
    ORDERS[latest_order_id]["status"] = "promo_gmail_received"

    product_name = PRODUCTS[ORDERS[latest_order_id]["product_id"]]["name"]

    # ✅ Send admin with buttons so you can mark delivered/rejected
    await bot_global.send_message(
        ADMIN_ID,
        "✅ PROMO GMAIL RECEIVED\n"
        f"🧾 Order: {latest_order_id}\n"
        f"📦 Product: {product_name}\n"
        f"👤 User ID: {message.from_user.id}\n"
        f"👤 Username: @{message.from_user.username}\n"
        f"📩 Gmail: {text}\n\n"
        "👉 Send the invite to this Gmail.",
        reply_markup=admin_kb(latest_order_id)
    )

    await message.reply(
        "✅ Gmail received!\n"
        "⏳ Please wait a few minutes — you will receive the invite if slots are available."
    )

# ================= PAYMENT CHECK LOOP =================
async def payment_watcher():
    while True:
        try:
            for order in list(ORDERS.values()):
                if order.get("status") == "waiting_payment":
                    invoice = await get_invoice(order["invoice_id"])
                    if not invoice:
                        continue

                    if invoice.get("status") == "paid" and order.get("status") != "paid":
                        order["status"] = "paid"
                        product = PRODUCTS[order["product_id"]]

                        await bot_global.send_message(
                            order["user_id"],
                            f"✅ Payment received for Order {order['order_id']}.\nAdmin will deliver shortly."
                        )

                        await bot_global.send_message(
                            ADMIN_ID,
                            "💰 PAYMENT CONFIRMED\n"
                            f"🧾 Order: {order['order_id']}\n"
                            f"👤 User: @{order.get('username')} ({order['user_id']})\n"
                            f"📦 Product: {product['name']}\n"
                            f"💵 Amount: {product['amount']} {product['asset']}",
                            reply_markup=admin_kb(order["order_id"])
                        )

        except Exception as e:
            print("WATCHER ERROR:", e)

        await asyncio.sleep(10)

# ================= RUN =================
async def main():
    global bot_global
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing")

    bot_global = Bot(BOT_TOKEN)

    await asyncio.gather(
        dp.start_polling(bot_global),
        payment_watcher()
    )

if __name__ == "__main__":
    asyncio.run(main())

