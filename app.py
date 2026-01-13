import asyncio, base64, hashlib, json, uuid, time, os
from typing import Dict, Optional

import httpx
from fastapi import FastAPI, Request, HTTPException

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= CONFIG =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

CRYPTOMUS_MERCHANT_ID = os.getenv("CRYPTOMUS_MERCHANT_ID")
CRYPTOMUS_API_KEY = os.getenv("CRYPTOMUS_API_KEY")
CRYPTOMUS_API = "https://api.cryptomus.com"

PORT = int(os.getenv("PORT", "8000"))
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL")  # e.g. https://your-app.up.railway.app

# ================= PRODUCTS =================
PRODUCTS = {
    "p1": {"name": "Product 1 (Digital)", "amount": "4.99", "currency": "USD"},
    "p2": {"name": "Product 2 (Digital)", "amount": "9.99", "currency": "USD"},
}

# order_id -> order data
ORDERS: Dict[str, dict] = {}

# ================= CRYPTOMUS SIGNING =================
def sign_cryptomus(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    encoded = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
    return hashlib.md5((encoded + CRYPTOMUS_API_KEY).encode("utf-8")).hexdigest()

async def create_invoice(order_id: str, product: dict, callback_url: str):
    payload = {
        "amount": product["amount"],
        "currency": product["currency"],
        "order_id": order_id,
        "url_callback": callback_url,
        "additional_data": product["name"],
    }
    headers = {
        "merchant": CRYPTOMUS_MERCHANT_ID,
        "sign": sign_cryptomus(payload),
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{CRYPTOMUS_API}/v1/payment", json=payload, headers=headers)
        r.raise_for_status()
        return r.json()

def verify_webhook(payload: dict) -> bool:
    incoming_sign = payload.get("sign")
    if not incoming_sign:
        return False
    data = dict(payload)
    data.pop("sign", None)
    return incoming_sign == sign_cryptomus(data)

# ================= TELEGRAM BOT =================
dp = Dispatcher()
bot_global: Optional[Bot] = None

def products_kb():
    kb = InlineKeyboardBuilder()
    for pid, p in PRODUCTS.items():
        kb.button(text=f"Buy {p['name']} — ${p['amount']}", callback_data=f"buy:{pid}")
    kb.adjust(1)
    return kb.as_markup()

def admin_paid_kb(order_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Mark Delivered", callback_data=f"delivered:{order_id}")
    kb.button(text="❌ Mark Rejected", callback_data=f"rejected:{order_id}")
    kb.adjust(2)
    return kb.as_markup()

@dp.message(CommandStart())
async def start(m):
    await m.answer("🛒 Choose a product:", reply_markup=products_kb())

@dp.callback_query(F.data.startswith("buy:"))
async def buy(c: CallbackQuery):
    pid = c.data.split(":")[1]
    product = PRODUCTS.get(pid)
    if not product:
        await c.answer("Product not found.", show_alert=True)
        return

    if not PUBLIC_BASE_URL:
        await c.message.answer("⚠️ Bot not configured: PUBLIC_BASE_URL is missing.")
        await c.answer()
        return

    order_id = str(uuid.uuid4())[:10]
    ORDERS[order_id] = {
        "order_id": order_id,
        "user_id": c.from_user.id,
        "username": c.from_user.username,
        "product_id": pid,
        "status": "invoice_created",
        "created_at": int(time.time()),
    }

    callback_url = f"{PUBLIC_BASE_URL}/webhook"
    invoice = await create_invoice(order_id, product, callback_url)
    pay_url = invoice.get("result", {}).get("url")

    ORDERS[order_id]["status"] = "invoice_sent"
    ORDERS[order_id]["invoice_url"] = pay_url

    await c.message.answer(
        f"🧾 Order: {order_id}\n"
        f"📦 {product['name']}\n"
        f"💳 Pay here:\n{pay_url}\n\n"
        "After payment, you’ll get confirmation here and admin will deliver manually ✅"
    )
    await c.answer()

@dp.callback_query(F.data.startswith(("delivered:", "rejected:")))
async def admin_mark(c: CallbackQuery):
    if c.from_user.id != ADMIN_ID:
        await c.answer("Not allowed.", show_alert=True)
        return

    action, order_id = c.data.split(":")
    order = ORDERS.get(order_id)
    if not order:
        await c.answer("Order not found.", show_alert=True)
        return

    if action == "delivered":
        order["status"] = "delivered"
        await c.message.edit_text(c.message.text + "\n\n✅ Marked as DELIVERED")
        # Optional: notify buyer that admin delivered (not the product)
        await bot_global.send_message(order["user_id"], f"✅ Order {order_id}: Marked delivered. Check your DMs / messages.")
        await c.answer("Marked delivered.")
    else:
        order["status"] = "rejected"
        await c.message.edit_text(c.message.text + "\n\n❌ Marked as REJECTED")
        await bot_global.send_message(order["user_id"], f"❌ Order {order_id}: Payment issue / rejected. Contact support.")
        await c.answer("Marked rejected.")

@dp.message(Command("orders"))
async def orders_cmd(m):
    if m.from_user.id != ADMIN_ID:
        return
    if not ORDERS:
        await m.answer("No orders yet.")
        return
    last = list(ORDERS.values())[-20:]
    lines = [f"{o['order_id']} — {o['status']} — {PRODUCTS[o['product_id']]['name']} — user {o['user_id']}" for o in last]
    await m.answer("Recent orders:\n" + "\n".join(lines))

# ================= WEBHOOK =================
app = FastAPI()

@app.post("/webhook")
async def cryptomus_webhook(req: Request):
    payload = await req.json()

    if not verify_webhook(payload):
        raise HTTPException(status_code=401, detail="Invalid signature")

    order_id = payload.get("order_id")
    status = payload.get("status")
    is_final = payload.get("is_final", False)

    # Only act on final PAID states
    if order_id in ORDERS and status in {"paid", "paid_over"} and is_final:
        order = ORDERS[order_id]
        if order["status"] not in {"paid", "delivered"}:
            order["status"] = "paid"
            order["paid_payload"] = payload

            product = PRODUCTS[order["product_id"]]

            # Notify buyer (no product delivery)
            await bot_global.send_message(
                order["user_id"],
                f"✅ Payment received for Order {order_id}.\nAdmin will deliver your product shortly."
            )

            # Notify admin with all details
            admin_msg = (
                "💰 PAYMENT CONFIRMED\n"
                f"🧾 Order: {order_id}\n"
                f"👤 User: @{order.get('username')} ({order['user_id']})\n"
                f"📦 Product: {product['name']}\n"
                f"💵 Amount: {product['amount']} {product['currency']}\n"
                f"🔗 Invoice: {order.get('invoice_url')}\n"
                f"📌 Status: {status} (final={is_final})\n"
            )
            await bot_global.send_message(ADMIN_ID, admin_msg, reply_markup=admin_paid_kb(order_id))

    return {"ok": True}

# ================= RUN =================
async def main():
    global bot_global
    bot_global = Bot(BOT_TOKEN)

    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=PORT, log_level="info"))

    await asyncio.gather(
        server.serve(),
        dp.start_polling(bot_global),
    )

if __name__ == "__main__":
    asyncio.run(main())
