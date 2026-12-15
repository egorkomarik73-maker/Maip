import asyncio
import logging
import os
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from sqlalchemy import (
    BigInteger, Boolean, DateTime, Float, ForeignKey,
    Integer, String, Text, select, func
)
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# ============ КОНФИГ ============
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

BOT_TOKEN = "9051982735:AAFr3LUJJrl1ZzjIRmIra31eQ8lW38lYqBU"
OWNER_ID = 8811081979

logging.basicConfig(level=logging.INFO)

# ============ БАЗА ============
engine = create_async_engine("sqlite+aiosqlite:///shop.db", echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=True)
    balance: Mapped[float] = mapped_column(Float, default=0)
    role: Mapped[str] = mapped_column(String(16), default="user")
    banned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[float] = mapped_column(Float, default=0)
    stock: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    product_id: Mapped[int] = mapped_column(Integer, ForeignKey("products.id"))
    price: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="paid")
    delivered_content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Application(Base):
    __tablename__ = "applications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    username: Mapped[str] = mapped_column(String(64), nullable=True)
    age: Mapped[str] = mapped_column(String(8))
    experience: Mapped[str] = mapped_column(Text)
    hours: Mapped[str] = mapped_column(String(32))
    about: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_user(tg_id: int) -> User:
    async with SessionLocal() as s:
        u = await s.get(User, tg_id)
        if not u:
            u = User(id=tg_id)
            s.add(u)
            await s.commit()
            await s.refresh(u)
        return u


async def is_admin(tg_id: int) -> bool:
    u = await get_user(tg_id)
    return u.role in ("admin", "owner")


async def is_owner(tg_id: int) -> bool:
    u = await get_user(tg_id)
    return u.role == "owner" or tg_id == OWNER_ID


# ============ КЛАВИАТУРЫ ============
def main_menu(is_admin_flag=False):
    kb = [
        [KeyboardButton(text="🛒 Магазин"), KeyboardButton(text="🎮 Проекты")],
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="💼 Подать заявку в админы")],
        [KeyboardButton(text="💬 Поддержка")],
    ]
    if is_admin_flag:
        kb.append([KeyboardButton(text="🛠 Админ-панель")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)


def admin_panel_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Товары", callback_data="admin_products"),
         InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton(text="📝 Заявки", callback_data="admin_apps"),
         InlineKeyboardButton(text="💰 Выдать баланс", callback_data="admin_balance")],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
    ])


def product_kb(pid: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Купить", callback_data=f"buy:{pid}")]
    ])


def app_review_kb(app_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Принять", callback_data=f"app_ok:{app_id}"),
         InlineKeyboardButton(text="❌ Отклонить", callback_data=f"app_no:{app_id}")]
    ])


# ============ СОСТОЯНИЯ ============
class ApplyForm(StatesGroup):
    age = State()
    experience = State()
    hours = State()
    about = State()
    confirm = State()


class AddProduct(StatesGroup):
    category = State()
    title = State()
    description = State()
    price = State()
    stock = State()
    content = State()


class Broadcast(StatesGroup):
    text = State()


class BalanceGive(StatesGroup):
    user_id = State()
    amount = State()


# ============ ХЕНДЛЕРЫ ============
router = Dispatcher(storage=MemoryStorage())  # временно, ниже переопределим


def setup_handlers(dp: Dispatcher):
    # ---------- СТАРТ ----------
    @dp.message(F.text == "/start")
    async def start(m: Message):
        await get_user(m.from_user.id)
        adm = await is_admin(m.from_user.id)
        await m.answer(
            f"👋 Привет, <b>{m.from_user.first_name}</b>!\n\n"
            "🛒 Здесь ты можешь купить аккаунты Telegram, доступ к проектам и подать заявку в админы.",
            reply_markup=main_menu(adm), parse_mode="HTML"
        )

    @dp.message(F.text == "👤 Профиль")
    async def profile(m: Message):
        u = await get_user(m.from_user.id)
        async with SessionLocal() as s:
            orders = (await s.execute(select(Order).where(Order.user_id == u.id))).scalars().all()
        await m.answer(
            f"👤 <b>Профиль</b>\n\n"
            f"🆔 ID: <code>{u.id}</code>\n"
            f"💰 Баланс: <b>{u.balance:.2f} ₽</b>\n"
            f"🛍 Покупок: <b>{len(orders)}</b>\n"
            f"🎖 Роль: <b>{u.role}</b>",
            parse_mode="HTML"
        )

    @dp.message(F.text == "💬 Поддержка")
    async def support(m: Message):
        await m.answer("💬 Напиши сюда: @your_support_username")

    # ---------- МАГАЗИН ----------
    @dp.message(F.text == "🛒 Магазин")
    async def shop(m: Message):
        async with SessionLocal() as s:
            items = (await s.execute(
                select(Product).where(Product.category == "account", Product.active == True)
            )).scalars().all()
        if not items:
            await m.answer("😔 Товаров пока нет.")
            return
        await m.answer("🛒 <b>Каталог аккаунтов:</b>", parse_mode="HTML")
        for p in items:
            await m.answer(
                f"<b>{p.title}</b>\n{p.description}\n\n💰 Цена: <b>{p.price:.2f} ₽</b>\n📦 В наличии: {p.stock}",
                parse_mode="HTML", reply_markup=product_kb(p.id)
            )

    @dp.message(F.text == "🎮 Проекты")
    async def projects(m: Message):
        async with SessionLocal() as s:
            items = (await s.execute(
                select(Product).where(Product.category == "project", Product.active == True)
            )).scalars().all()
        if not items:
            await m.answer("😔 Проектов пока нет.")
            return
        await m.answer("🎮 <b>Наши проекты:</b>", parse_mode="HTML")
        for p in items:
            await m.answer(
                f"<b>{p.title}</b>\n{p.description}\n\n💰 Цена: <b>{p.price:.2f} ₽</b>",
                parse_mode="HTML", reply_markup=product_kb(p.id)
            )

    @dp.callback_query(F.data.startswith("buy:"))
    async def buy(cb: CallbackQuery):
        pid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            p = await s.get(Product, pid)
            if not p or p.stock <= 0:
                await cb.answer("Нет в наличии ❌", show_alert=True)
                return
            u = await s.get(User, cb.from_user.id)
            if u.balance < p.price:
                await cb.answer(f"Недостаточно средств. Нужно {p.price:.2f} ₽", show_alert=True)
                return
            u.balance -= p.price
            p.stock -= 1
            s.add(Order(user_id=u.id, product_id=p.id, price=p.price, delivered_content=p.content))
            await s.commit()
            content = p.content
        await cb.message.answer(
            f"✅ Покупка успешна!\n\n📦 Товар:\n<code>{content}</code>",
            parse_mode="HTML"
        )
        await cb.answer("Куплено ✅")

    # ---------- АНКЕТА В АДМИНЫ ----------
    @dp.message(F.text == "💼 Подать заявку в админы")
    async def start_apply(m: Message, state: FSMContext):
        await state.set_state(ApplyForm.age)
        await m.answer("📝 <b>Анкета в админы</b>\n\n1️⃣ Сколько тебе лет?", parse_mode="HTML")

    @dp.message(ApplyForm.age)
    async def a1(m: Message, state: FSMContext):
        await state.update_data(age=m.text)
        await state.set_state(ApplyForm.experience)
        await m.answer("2️⃣ Опыт администрирования:")

    @dp.message(ApplyForm.experience)
    async def a2(m: Message, state: FSMContext):
        await state.update_data(experience=m.text)
        await state.set_state(ApplyForm.hours)
        await m.answer("3️⃣ Сколько часов в день готов уделять?")

    @dp.message(ApplyForm.hours)
    async def a3(m: Message, state: FSMContext):
        await state.update_data(hours=m.text)
        await state.set_state(ApplyForm.about)
        await m.answer("4️⃣ Почему именно ты?")

    @dp.message(ApplyForm.about)
    async def a4(m: Message, state: FSMContext):
        await state.update_data(about=m.text)
        data = await state.get_data()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Отправить", callback_data="apply_send")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="apply_cancel")],
        ])
        await state.set_state(ApplyForm.confirm)
        await m.answer(
            f"📋 <b>Проверь анкету:</b>\n\n"
            f"👤 Возраст: {data['age']}\n"
            f"💼 Опыт: {data['experience']}\n"
            f"⏰ Часов/день: {data['hours']}\n"
            f"📝 О себе: {data['about']}",
            reply_markup=kb, parse_mode="HTML"
        )

    @dp.callback_query(F.data == "apply_cancel")
    async def cancel(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.message.edit_text("❌ Заявка отменена.")

    @dp.callback_query(F.data == "apply_send")
    async def send(cb: CallbackQuery, state: FSMContext, bot: Bot):
        data = await state.get_data()
        async with SessionLocal() as s:
            app = Application(
                user_id=cb.from_user.id, username=cb.from_user.username,
                age=data["age"], experience=data["experience"],
                hours=data["hours"], about=data["about"]
            )
            s.add(app)
            await s.commit()
            await s.refresh(app)
        text = (
            f"📥 <b>Новая заявка #{app.id}</b>\n\n"
            f"👤 @{cb.from_user.username or '—'} (<code>{cb.from_user.id}</code>)\n"
            f"Возраст: {data['age']}\n"
            f"Опыт: {data['experience']}\n"
            f"Часов/день: {data['hours']}\n"
            f"О себе: {data['about']}"
        )
        try:
            await bot.send_message(OWNER_ID, text, reply_markup=app_review_kb(app.id), parse_mode="HTML")
        except Exception:
            pass
        await cb.message.edit_text("✅ Заявка отправлена на рассмотрение!")
        await state.clear()

    # ---------- АДМИН-ПАНЕЛЬ ----------
    @dp.message(F.text == "🛠 Админ-панель")
    async def panel(m: Message):
        if not await is_admin(m.from_user.id):
            return
        await m.answer("🛠 <b>Админ-панель</b>", reply_markup=admin_panel_kb(), parse_mode="HTML")

    @dp.callback_query(F.data == "admin_stats")
    async def stats(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            users = (await s.execute(select(func.count(User.id)))).scalar()
            orders = (await s.execute(select(func.count(Order.id)))).scalar()
            revenue = (await s.execute(select(func.coalesce(func.sum(Order.price), 0)))).scalar()
            apps = (await s.execute(select(func.count(Application.id)).where(Application.status == "pending"))).scalar()
        await cb.message.answer(
            f"📊 <b>Статистика</b>\n\n"
            f"👥 Юзеров: <b>{users}</b>\n"
            f"🛍 Заказов: <b>{orders}</b>\n"
            f"💰 Выручка: <b>{revenue:.2f} ₽</b>\n"
            f"📝 Заявок в ожидании: <b>{apps}</b>",
            parse_mode="HTML"
        )
        await cb.answer()

    # --- товары ---
    @dp.callback_query(F.data == "admin_products")
    async def products_menu(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить товар", callback_data="product_add")],
            [InlineKeyboardButton(text="📋 Список товаров", callback_data="product_list")],
        ])
        await cb.message.answer("📦 Управление товарами:", reply_markup=kb)
        await cb.answer()

    @dp.callback_query(F.data == "product_add")
    async def add_product(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        await state.set_state(AddProduct.category)
        await cb.message.answer("Категория? Напиши: <code>account</code> или <code>project</code>", parse_mode="HTML")
        await cb.answer()

    @dp.message(AddProduct.category)
    async def p1(m: Message, state: FSMContext):
        await state.update_data(category=m.text.strip())
        await state.set_state(AddProduct.title)
        await m.answer("Название товара:")

    @dp.message(AddProduct.title)
    async def p2(m: Message, state: FSMContext):
        await state.update_data(title=m.text)
        await state.set_state(AddProduct.description)
        await m.answer("Описание:")

    @dp.message(AddProduct.description)
    async def p3(m: Message, state: FSMContext):
        await state.update_data(description=m.text)
        await state.set_state(AddProduct.price)
        await m.answer("Цена (число, ₽):")

    @dp.message(AddProduct.price)
    async def p4(m: Message, state: FSMContext):
        try:
            price = float(m.text.replace(",", "."))
        except Exception:
            await m.answer("Введи число!")
            return
        await state.update_data(price=price)
        await state.set_state(AddProduct.stock)
        await m.answer("Кол-во в наличии:")

    @dp.message(AddProduct.stock)
    async def p5(m: Message, state: FSMContext):
        try:
            stock = int(m.text)
        except Exception:
            await m.answer("Введи целое число!")
            return
        await state.update_data(stock=stock)
        await state.set_state(AddProduct.content)
        await m.answer("Что выдавать после оплаты:")

    @dp.message(AddProduct.content)
    async def p6(m: Message, state: FSMContext):
        data = await state.get_data()
        async with SessionLocal() as s:
            s.add(Product(
                category=data["category"], title=data["title"], description=data["description"],
                price=data["price"], stock=data["stock"], content=m.text
            ))
            await s.commit()
        await state.clear()
        await m.answer("✅ Товар добавлен!")

    @dp.callback_query(F.data == "product_list")
    async def product_list(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            items = (await s.execute(select(Product))).scalars().all()
        text = "📋 <b>Товары:</b>\n\n" + "\n".join(
            f"#{p.id} [{p.category}] {p.title} — {p.price:.0f}₽ (ост. {p.stock})" for p in items
        ) if items else "Пусто."
        await cb.message.answer(text, parse_mode="HTML")
        await cb.answer()

    # --- заявки ---
    @dp.callback_query(F.data == "admin_apps")
    async def apps_menu(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            apps = (await s.execute(select(Application).where(Application.status == "pending"))).scalars().all()
        if not apps:
            await cb.message.answer("Нет новых заявок.")
            await cb.answer()
            return
        for a in apps:
            await cb.message.answer(
                f"📝 Заявка #{a.id}\n@{a.username or '—'} | {a.age} лет\n"
                f"Опыт: {a.experience}\nЧасов: {a.hours}\nО себе: {a.about}",
                reply_markup=app_review_kb(a.id)
            )
        await cb.answer()

    @dp.callback_query(F.data.startswith("app_ok:"))
    async def app_ok(cb: CallbackQuery, bot: Bot):
        if not await is_admin(cb.from_user.id):
            return
        aid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            a = await s.get(Application, aid)
            if not a:
                return
            a.status = "approved"
            u = await s.get(User, a.user_id)
            if u:
                u.role = "admin"
            await s.commit()
            uid = a.user_id
        try:
            await bot.send_message(uid, "🎉 Поздравляем! Твоя заявка одобрена. Ты теперь админ.")
        except Exception:
            pass
        await cb.message.edit_text(cb.message.text + "\n\n✅ ОДОБРЕНО")
        await cb.answer("Одобрено")

    @dp.callback_query(F.data.startswith("app_no:"))
    async def app_no(cb: CallbackQuery, bot: Bot):
        if not await is_admin(cb.from_user.id):
            return
        aid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            a = await s.get(Application, aid)
            if not a:
                return
            a.status = "rejected"
            await s.commit()
            uid = a.user_id
        try:
            await bot.send_message(uid, "😔 К сожалению, заявка отклонена.")
        except Exception:
            pass
        await cb.message.edit_text(cb.message.text + "\n\n❌ ОТКЛОНЕНО")
        await cb.answer("Отклонено")

    # --- баланс ---
    @dp.callback_query(F.data == "admin_balance")
    async def bal_start(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        await state.set_state(BalanceGive.user_id)
        await cb.message.answer("Введи ID юзера:")
        await cb.answer()

    @dp.message(BalanceGive.user_id)
    async def bal_uid(m: Message, state: FSMContext):
        if not m.text.isdigit():
            await m.answer("Только цифры!")
            return
        await state.update_data(uid=int(m.text))
        await state.set_state(BalanceGive.amount)
        await m.answer("Сколько ₽ начислить (можно минус):")

    @dp.message(BalanceGive.amount)
    async def bal_amt(m: Message, state: FSMContext):
        try:
            amt = float(m.text.replace(",", "."))
        except Exception:
            await m.answer("Число!")
            return
        data = await state.get_data()
        async with SessionLocal() as s:
            u = await s.get(User, data["uid"])
            if not u:
                await m.answer("Юзер не найден")
                await state.clear()
                return
            u.balance += amt
            await s.commit()
        await m.answer(f"✅ Начислено {amt:.2f} ₽ юзеру {data['uid']}")
        await state.clear()

    # --- рассылка ---
    @dp.callback_query(F.data == "admin_broadcast")
    async def b_start(cb: CallbackQuery, state: FSMContext):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True)
            return
        await state.set_state(Broadcast.text)
        await cb.message.answer("Введи текст рассылки:")
        await cb.answer()

    @dp.message(Broadcast.text)
    async def b_send(m: Message, state: FSMContext, bot: Bot):
        if not await is_owner(m.from_user.id):
            return
        async with SessionLocal() as s:
            users = (await s.execute(select(User))).scalars().all()
        ok, fail = 0, 0
        for u in users:
            try:
                await bot.send_message(u.id, m.text, parse_mode="HTML")
                ok += 1
            except Exception:
                fail += 1
        await m.answer(f"📢 Рассылка завершена.\n✅ {ok}\n❌ {fail}")
        await state.clear()


# ============ ЗАПУСК ============
async def main():
    await init_db()

    async with SessionLocal() as s:
        u = await s.get(User, OWNER_ID)
        if not u:
            s.add(User(id=OWNER_ID, role="owner"))
            await s.commit()
        elif u.role != "owner":
            u.role = "owner"
            await s.commit()

    bot = Bot(BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    setup_handlers(dp)

    print("Бот запущен ✅")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())