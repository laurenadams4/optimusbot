import asyncio
import os
import uuid
import time
from typing import Dict, Optional

import httpx
from fastapi import FastAPI, Request, HTTPException

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================== CONFIG ==================
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

OXOPAY_MERCHANT_NAME = os.getenv("OXOPAY_MERCHANT_NAME")
OXOPAY_API_KEY = os.getenv("OXOPAY_API_KEY")
OXOPAY_API = "https://api.oxapay.com"

PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL")
PORT = int(os.getenv("PORT", "8000"))

# ================== PRODUCTS ==================
PRODUCTS = {
    "p1": {
        "name": "Digital Product 1",
        "amount": "4.99",
        "currency": "USD"
    },
    "p2": {
        "name": "Digital Product 2",
        "amount": "9.99",
        "currency": "USD"
    }
}

# order_id -> data
ORDERS: Dict[str, dict] = {}

# ================== OXOPAY ==================
async def create_invoice(order_id: str, product: dict):
    payload = {
        "merchant": OXOPAY_MERCHANT_NAME,
        "amount": product["amount"],
        "currency": product["currency"],
        "order_id": order_id,
        "callback_url": f"{PUBLIC_BASE_URL}/webhook",
        "description": product["name"]
    }

    headers = {
        "Authorization": f"Bearer {OXOPAY_API_KEY}",
        "Content-Type": "application/json"
    }

    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            f"{OXOPAY_API}/api/createInvoice",
            json=payload,
            headers=headers
        )
        r.raise_for_status()
        return r.json()


def verify_oxopay_webhook(payload: dict) -> bool:
    return payload.get("merchant_name") == OXOPAY_MERCHANT_NAME


# ================== TELEGRAM BOT ==================
dp = Dispatcher()
bot_global: Optional[Bot] = None

def products_kb():
    kb = InlineKeyboardBuilder()
    for pid, p in PRODUCTS.items():
        kb.button(
            text=f"Buy {p['name']} — ${p['amount']}",
            callback_data=f"buy:{pid}"
        )
    kb.adjust(1)
    return kb.as_markup()

def admin_action_kb(order_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Mark Delivered", callback_data=f"delivered:{order_id}")
    kb.button(text="❌ Reject", callback_data=f"rejected:{order_id}")
    kb.adjust(2)
    return kb.as_markup()

@dp.message(CommandStart())
async def start(message):
    await message.answer("🛒 Choose a product:", reply_markup=products_kb())

@dp.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery):
    pid = callback.data.split(":")[1]
    product = PRODUCTS.get(pid)

    if not product:
        await callback.answer("Product not found", show_alert=True)
        return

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
    pay_url = invoice.get("payment_url") or invoice.get("url")

    ORDERS[order_id]["status"] = "invoice_sent"
    ORDERS[order_id]["invoice_url"] = pay_url

    await callback.message.answer(
        f"🧾 Order ID: {order_id}\n"
        f"📦 Product: {product['name']}\n"
        f"💳 Pay here:\n{pay_url}\n\n"
        "After payment, admin will deliver your product manually ✅"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith(("delivered:", "rejected:")))
async def admin_mark(callback: CallbackQuery):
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
        await callback.message.edit_text(callback.message.text + "\n\n✅ Marked as DELIVERED")
        await bot_global.send_message(
            order["user_id"],
            f"✅ Order {order_id} has been delivered by admin."
        )
        await callback.answer("Delivered")
    else:
        order["status"] = "rejected"
        await callback.message.edit_text(callback.message.text + "\n\n❌ Marked as REJECTED")
        await bot_global.send_message(
            order["user_id"],
            f"❌ Order {order_id} was rejected. Please contact support."
        )
        await callback.answer("Rejected")

@dp.message(Command("orders"))
async def orders_cmd(message):
    if message.from_user.id != ADMIN_ID:
        return

    if not ORDERS:
        await message.answer("No orders yet.")
        return

    lines = []
    for o in list(ORDERS.values())[-20:]:
        lines.append(f"{o['order_id']} — {o['status']} — {PRODUCTS[o['product_id']]['name']}")
    await message.answer("Recent orders:\n" + "\n".join(lines))

# ================== WEBHOOK ==================
app = FastAPI()

@app.post("/webhook")
async def oxopay_webhook(req: Request):
    payload = await req.json()

    if not verify_oxopay_webhook(payload):
        raise HTTPException(status_code=401, detail="Invalid webhook")

    order_id = payload.get("order_id")
    status = payload.get("status")

    if order_id in ORDERS and status == "paid":
        order = ORDERS[order_id]
        if order["status"] != "paid":
            order["status"] = "paid"

            product = PRODUCTS[order["product_id"]]

            # Buyer notification
            await bot_global.send_message(
                order["user_id"],
                f"✅ Payment received for Order {order_id}.\nAdmin will deliver shortly."
            )

            # Admin notification
            await bot_global.send_message(
                ADMIN_ID,
                "💰 PAYMENT CONFIRMED\n"
                f"🧾 Order: {order_id}\n"
                f"👤 User: @{order.get('username')} ({order['user_id']})\n"
                f"📦 Product: {product['name']}\n"
                f"💵 Amount: {product['amount']} {product['currency']}",
                reply_markup=admin_action_kb(order_id)
            )

    return {"ok": True}

# ================== RUN ==================
async def main():
    global bot_global
    bot_global = Bot(BOT_TOKEN)

    import uvicorn
    server = uvicorn.Server(
        uvicorn.Config(app, host="0.0.0.0", port=PORT, log_level="info")
    )

    await asyncio.gather(
        server.serve(),
        dp.start_polling(bot_global),
    )

if __name__ == "__main__":
    asyncio.run(main())
