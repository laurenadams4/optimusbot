import asyncio
import json
import os
import uuid
import time
from typing import Dict, Optional, List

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

# ================= STORAGE =================
ORDERS_FILE = "orders.json"
ORDERS: Dict[str, dict] = {}  # order_id -> order data


def load_orders() -> Dict[str, dict]:
    """
    Loads orders from ORDERS_FILE into memory.
    Returns empty dict if file doesn't exist or invalid.
    """
    if not os.path.exists(ORDERS_FILE):
        return {}
    try:
        with open(ORDERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
        return {}
    except Exception as e:
        print("LOAD ORDERS ERROR:", e)
        return {}


def save_orders() -> None:
    """
    Saves current ORDERS dict into ORDERS_FILE.
    Uses atomic write to avoid corruption.
    """
    try:
        tmp = ORDERS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ORDERS, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ORDERS_FILE)
    except Exception as e:
        print("SAVE ORDERS ERROR:", e)


def set_order(order_id: str, updates: dict) -> None:
    """
    Updates an order and persists to disk.
    """
    if order_id not in ORDERS:
        ORDERS[order_id] = {"order_id": order_id}
    ORDERS[order_id].update(updates)
    save_orders()


# ================= PRODUCTS =================
PRODUCTS = {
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
        "assetajHygHlICkwEGcDZvTUdfk "asset": "USDT",
        "description": "🎨 <b>Plan:</b> Canva Pro\n"
                       "💰 <b>Price:</b> $3.99\n"
                       "⏳ <b>Validity:</b> 1 Year\n"
                       "📩 <b>Activation:</b> After payment, admin will contact you\n"
                       "✉️ <b>Email:</b> Share the email where you want activation\n"
                       "🔗 <b>Access:</b> Admin will send an invite to your email\n"
                       "✅ <b>Activation:</b> Accept the invite to complete activation"
    }
}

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


def main_menu_kb():
    kb = InlineKeyboardBuilder()
    for pid, p in PRODUCTS.items():
        kb.button(text=f"🛒 Buy {p['name']} — {p['amount']} {p['asset']}", callback_data=f"buy:{pid}")
        kb.button(text=f"ℹ️ {p['name']} details", callback_data=f"details:{pid}")
    kb.button(text="📦 My Orders", callback_data="orders:mine")
    kb.adjust(1, 1, 1)
    return kb.as_markup()


def back_main_kb():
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


def orders_list_kb(order_ids: List[str]):
    kb = InlineKeyboardBuilder()
    for oid in order_ids:
        kb.button(text=f"🔎 View {oid}", callback_data=f"order:view:{oid}")
    kb.button(text="⬅ Back", callback_data="back:main")
    kb.adjust(1)
    return kb.as_markup()


def order_view_back_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅ Back to Orders", callback_data="orders:mine")
    kb.button(text="🏠 Main Menu", callback_data="back:main")
    kb.adjust(1, 1)
    return kb.as_markup()


def order_view_pay_kb(order_id: str, pay_url: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="💳 Pay Now", url=pay_url)
    kb.button(text="✅ I paid", callback_data=f"paid:{order_id}")
    kb.button(text="⬅ Back to Orders", callback_data="orders:mine")
    kb.adjust(1, 1, 1)
    return kb.as_markup()


def status_label(status: str) -> str:
    mapping = {
        "invoice_created": "🧾 Invoice created",
        "waiting_payment": "⏳ Waiting payment",
        "paid": "✅ Paid",
        "delivered": "✅ Delivered",
        "rejected": "❌ Rejected"
    }
    return mapping.get(status, status)


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer("🛒 <b>Choose a product:</b>", reply_markup=main_menu_kb(), parse_mode="HTML")


@dp.callback_query(F.data == "back:main")
async def back_main(callback: CallbackQuery):
    await callback.message.edit_text(
        "🛒 <b>Choose a product:</b>",
        reply_markup=main_menu_kb(),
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
        reply_markup=back_main_kb(),
        parse_mode="HTML",
        disable_web_page_preview=True
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery):
    try:
        pid = callback.data.split(":", 1)[1]
        product = PRODUCTS[pid]

        order_id = str(uuid.uuid4())[:10]

        set_order(order_id, {
            "order_id": order_id,
            "user_id": callback.from_user.id,
            "username": callback.from_user.username,
            "product_id": pid,
            "status": "invoice_created",
            "created_at": int(time.time()),
            "paid_clicked": False
        })

        invoice = await create_invoice(order_id, product)

        set_order(order_id, {
            "invoice_id": invoice["invoice_id"],
            "pay_url": invoice["pay_url"],
            "status": "waiting_payment"
        })

        text = (
            f"🧾 <b>Order ID:</b> {order_id}\n"
            f"📦 <b>Product:</b> {product['name']}\n"
            f"💵 <b>Amount:</b> {product['amount']} {product['asset']}\n\n"
            "Tap <b>Pay Now</b> to pay.\n"
            "⏳ Payment is verified automatically.\n"
            "✅ You may click <b>I paid</b> to notify admin for faster manual checking."
        )

        await callback.message.edit_text(
            text,
            reply_markup=buy_screen_kb(order_id, invoice["pay_url"]),
            parse_mode="HTML",
            disable_web_page_preview=True
        )
        await callback.answer()

    except Exception as e:
        print("CRYPTOBOT ERROR:", e)
        await callback.answer()
        await callback.message.edit_text(
            "❌ <b>Payment system error.</b>\nTry again later.",
            reply_markup=back_main_kb(),
            parse_mode="HTML"
        )


@dp.callback_query(F.data == "orders:mine")
async def my_orders(callback: CallbackQuery):
    uid = callback.from_user.id
    mine = [o for o in ORDERS.values() if o.get("user_id") == uid]
    mine.sort(key=lambda x: x.get("created_at", 0), reverse=True)

    if not mine:
        await callback.message.edit_text(
            "📦 <b>My Orders</b>\n\nNo orders yet.",
            reply_markup=back_main_kb(),
            parse_mode="HTML"
        )
        await callback.answer()
        return

    recent = mine[:10]
    lines = []
    order_ids = []
    for o in recent:
        oid = o["order_id"]
        product = PRODUCTS[o["product_id"]]["name"]
        st = status_label(o.get("status", ""))
        lines.append(f"• <b>{oid}</b> — {st} — {product}")
        order_ids.append(oid)

    text = "📦 <b>My Orders</b>\n\n" + "\n".join(lines) + "\n\nSelect an order to view:"
    await callback.message.edit_text(
        text,
        reply_markup=orders_list_kb(order_ids),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("order:view:"))
async def order_view(callback: CallbackQuery):
    order_id = callback.data.split(":", 2)[2]
    order = ORDERS.get(order_id)
    if not order or order.get("user_id") != callback.from_user.id:
        await callback.answer("Order not found", show_alert=True)
        return

    product = PRODUCTS[order["product_id"]]
    st = status_label(order.get("status", ""))

    text = (
        f"🧾 <b>Order:</b> {order_id}\n"
        f"📦 <b>Product:</b> {product['name']}\n"
        f"💵 <b>Amount:</b> {product['amount']} {product['asset']}\n"
        f"📌 <b>Status:</b> {st}\n"
    )

    if order.get("status") in ("waiting_payment", "invoice_created"):
        pay_url = order.get("pay_url")
        if not pay_url and order.get("invoice_id"):
            inv = await get_invoice(order["invoice_id"])
            if inv:
                pay_url = inv.get("pay_url")
                set_order(order_id, {"pay_url": pay_url})

        if pay_url:
            text += "\nTap <b>Pay Now</b> to pay, or <b>I paid</b> after payment."
            kb = order_view_pay_kb(order_id, pay_url)
        else:
            text += "\n❌ Payment link not available. Please create a new order."
            kb = order_view_back_kb()
    else:
        kb = order_view_back_kb()

    await callback.message.edit_text(
        text,
        reply_markup=kb,
        parse_mode="HTML",
        disable_web_page_preview=True
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("paid:"))
async def user_claim_paid(callback: CallbackQuery):
    order_id = callback.data.split(":", 1)[1]
    order = ORDERS.get(order_id)

    if not order:
        await callback.answer("Order not found", show_alert=True)
        return

    if order.get("user_id") != callback.from_user.id:
        await callback.answer("Not allowed", show_alert=True)
        return

    if order.get("paid_clicked"):
        await callback.answer("Already noted ✅")
        return

    set_order(order_id, {"paid_clicked": True})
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
        reply_markup=order_view_back_kb(),
        parse_mode="HTML",
        disable_web_page_preview=True
    )

    await bot_global.send_message(
        ADMIN_ID,
        "⚠️ USER CLICKED 'I PAID'\n"
        f"🧾 Order: {order_id}\n"
        f"👤 User: @{order.get('username')} ({order.get('user_id')})\n"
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
        set_order(order_id, {"status": "delivered"})
        await callback.message.edit_text(callback.message.text + "\n\n✅ Delivered")
        await bot_global.send_message(order["user_id"], f"✅ Order {order_id} delivered. Check your messages.")
    else:
        set_order(order_id, {"status": "rejected"})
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
        f"{o['order_id']} — {o.get('status')} — {PRODUCTS[o['product_id']]['name']}"
        for o in list(ORDERS.values())[-20:]
    ]
    await message.answer("Recent orders:\n" + "\n".join(lines))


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
                        set_order(order["order_id"], {"status": "paid"})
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

    global ORDERS
    ORDERS = load_orders()  # Load persisted orders on startup

    bot_global = Bot(BOT_TOKEN)

    await asyncio.gather(
        dp.start_polling(bot_global),
        payment_watcher()
    )


if __name__ == "__main__":
    asyncio.run(main())

