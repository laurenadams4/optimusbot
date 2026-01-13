import asyncio
import os
import uuid
import time
from typing import Dict, Optional

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= CONFIG =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
CRYPTOBOT_TOKEN = os.getenv("CRYPTOBOT_TOKEN")

CRYPTOBOT_API = "https://pay.crypt.bot/api"

# ================= PRODUCTS =================
PRODUCTS = {
    "p1": {
        "name": "Linkedin Premium",
        "amount": "4.99",
        "asset": "USDT",
        "description": "💼 **LinkedIn Premium – Career Plan**\n\n📌 **Plan:** Premium Career  \n⏳ **Validity:** 3 Months\n\n🔗 **Activation:**  \nAfter purchase, a redeem link will be sent to you. You can activate the plan yourself on LinkedIn. During activation, LinkedIn may ask for a card or payment method for verification, similar to a free trial.  \n✅ No charges are made during the validity period."


    },
    "p2": {
        "name": "Canva Pro",
        "amount": "3.99",
        "asset": "USDT",
        "description": "🎨 Plan: Canva Pro\n💰 Price: $3.99\n⏳ Validity: 1 Year\n📩 Activation: After payment, admin will contact you\n✉️ Email: Share the email where you want activation\n🔗 Access: Admin will send an invite to your email\n✅ Activation: Accept the invite to complete activation"

    }
}

# order_id -> order data
ORDERS: Dict[str, dict] = {}

# ================= CRYPTOBOT =================
async def create_invoice(order_id: str, product: dict):
    headers = {"Crypto-Pay-API-Token": CRYPTOBOT_TOKEN}
    payload = {
        "asset": product["asset"],
        "amount": product["amount"],
        "description": f"{product['name']} | Order {order_id}",
        "payload": order_id
    }

    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            f"{CRYPTOBOT_API}/createInvoice",
            json=payload,
            headers=headers
        )
        r.raise_for_status()
        return r.json()["result"]

# ================= TELEGRAM BOT =================
dp = Dispatcher()
bot_global: Optional[Bot] = None

def products_kb():
    kb = InlineKeyboardBuilder()
    for pid, p in PRODUCTS.items():
        kb.button(
            text=f"Buy {p['name']} — {p['amount']} {p['asset']}",
            callback_data=f"buy:{pid}"
        )
        kb.button(
            text=f"{p['name']} details",
            callback_data=f"details:{pid}"
        )
    kb.adjust(1, 1)  # two rows per product: Buy then Details
    return kb.as_markup()

def admin_kb(order_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Mark Delivered", callback_data=f"delivered:{order_id}")
    kb.button(text="❌ Reject", callback_data=f"rejected:{order_id}")
    kb.adjust(2)
    return kb.as_markup()

@dp.message(CommandStart())
async def start(message):
    await message.answer("🛒 Choose a product:", reply_markup=products_kb())

@dp.callback_query(F.data.startswith("details:"))
async def details(callback: CallbackQuery):
    pid = callback.data.split(":")[1]
    p = PRODUCTS.get(pid)
    if not p:
        await callback.answer("Product not found", show_alert=True)
        return

    await callback.message.answer(
        f"ℹ️ *{p['name']}*\n"
        f"💵 Price: {p['amount']} {p['asset']}\n\n"
        f"{p.get('description', 'No details added.')}",
        parse_mode="Markdown"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery):
    try:
        pid = callback.data.split(":")[1]
        product = PRODUCTS[pid]

        order_id = str(uuid.uuid4())[:10]
        ORDERS[order_id] = {
            "order_id": order_id,
            "user_id": callback.from_user.id,
            "username": callback.from_user.username,
            "product_id": pid,
            "status": "invoice_created",
            "created_at": int(time.time())
        }

        invoice = await create_invoice(order_id, product)

        ORDERS[order_id]["invoice_id"] = invoice["invoice_id"]
        ORDERS[order_id]["status"] = "waiting_payment"

        await callback.message.answer(
            f"🧾 Order ID: {order_id}\n"
            f"📦 Product: {product['name']}\n"
            f"💳 Pay here:\n{invoice['pay_url']}\n\n"
            "After payment, admin will deliver manually ✅"
        )
        await callback.answer()

    except Exception as e:
        await callback.message.answer("❌ Payment system error. Try again later.")
        print("CRYPTOBOT ERROR:", e)
        await callback.answer()

@dp.callback_query(F.data.startswith(("delivered:", "rejected:")))
async def admin_action(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Not allowed", show_alert=True)
        return

    action, order_id = callback.data.split(":")
    order = ORDERS.get(order_id)
    if not order:
        await callback.answer("Order not found", show_alert=True)
        return

    if action == "delivered":
        order["status"] = "delivered"
        await callback.message.edit_text(callback.message.text + "\n\n✅ Delivered")
        await bot_global.send_message(
            order["user_id"],
            f"✅ Order {order_id} delivered. Check your messages."
        )
    else:
        order["status"] = "rejected"
        await callback.message.edit_text(callback.message.text + "\n\n❌ Rejected")
        await bot_global.send_message(
            order["user_id"],
            f"❌ Order {order_id} rejected. Contact support."
        )

    await callback.answer()

@dp.message(Command("orders"))
async def orders_cmd(message):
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

# ================= PAYMENT CHECK LOOP =================
async def payment_watcher():
    headers = {"Crypto-Pay-API-Token": CRYPTOBOT_TOKEN}

    async with httpx.AsyncClient(timeout=20) as client:
        while True:
            for order in ORDERS.values():
                if order["status"] == "waiting_payment":
                    r = await client.get(
                        f"{CRYPTOBOT_API}/getInvoices",
                        headers=headers,
                        params={"invoice_ids": order["invoice_id"]}
                    )
                    r.raise_for_status()

                    items = r.json()["result"]["items"]
                    if not items:
                        continue
                    invoice = items[0]

                    if invoice["status"] == "paid" and order["status"] != "paid":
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
            await asyncio.sleep(10)

# ================= RUN =================
async def main():
    global bot_global
    bot_global = Bot(BOT_TOKEN)

    await asyncio.gather(
        dp.start_polling(bot_global),
        payment_watcher()
    )

if __name__ == "__main__":
    asyncio.run(main())
