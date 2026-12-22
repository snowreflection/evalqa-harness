"""SQLite database bootstrap, schema and parameterized helpers for EvalQA Harness.

All SQL executed here uses qmark (?) placeholders. The only string-formatted SQL is
static trusted DDL; user-controlled input never becomes part of a SQL statement.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import DEFAULT_DB_PATH


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'agent', 'admin')),
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    name_zh TEXT NOT NULL,
    name_en TEXT NOT NULL,
    description_zh TEXT NOT NULL DEFAULT '',
    description_en TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    stock INTEGER NOT NULL DEFAULT 0 CHECK (stock >= 0),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','paid','shipped','delivered','cancelled','refunded')),
    total_cents INTEGER NOT NULL DEFAULT 0,
    tracking_no TEXT,
    refund_eligible INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id)
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    order_id INTEGER,
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','resolved','closed')),
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (order_id) REFERENCES orders(id)
);

CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('product','service')),
    target_id INTEGER NOT NULL,
    score INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, target_type, target_id),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS kb_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_zh TEXT NOT NULL,
    title_en TEXT NOT NULL,
    content_zh TEXT NOT NULL,
    content_en TEXT NOT NULL,
    category TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def hash_password(raw: str) -> str:
    return hashlib.sha256(("evalqa-salt::" + raw).encode("utf-8")).hexdigest()


def connect(db_path: str | os.PathLike | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    conn = sqlite3.connect(str(path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_connection(db_path: str | os.PathLike | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


_USERS = [
    (1, "customer1", "customer123", "customer", "张小明"),
    (2, "customer2", "customer123", "customer", "李小红"),
    (3, "agent1", "agent123", "agent", "客服一号"),
    (4, "admin1", "admin123", "admin", "管理员"),
]


_PRODUCTS = [
    ("SKU-1001", "无线蓝牙耳机", "Wireless Bluetooth Headset", "主动降噪，续航30小时，支持蓝牙5.3。", "Active noise cancelling, 30-hour battery life, Bluetooth 5.3.", "electronics", 29900, 120),
    ("SKU-1002", "智能手表 Pro", "Smart Watch Pro", "心率血氧监测，支持50米防水。", "Heart rate and blood oxygen monitoring, 50-meter water resistance.", "electronics", 89900, 60),
    ("SKU-1003", "USB-C 快充数据线", "USB-C Fast Charging Cable", "支持100W快充，编织线身更耐用。", "Supports 100W fast charging with a braided cable.", "electronics", 4900, 500),
    ("SKU-1004", "机械键盘 K87", "Mechanical Keyboard K87", "87键热插拔轴体，RGB背光。", "87-key hot-swappable switches with RGB backlight.", "electronics", 39900, 75),
    ("SKU-1005", "便携充电宝 10000mAh", "Portable Power Bank 10000mAh", "双USB输出，支持22.5W快充。", "Dual USB output with 22.5W fast charging.", "electronics", 15900, 200),
    ("SKU-1006", "4K 显示器 27英寸", "4K Monitor 27-inch", "IPS 面板，144Hz 刷新率。", "IPS panel with 144Hz refresh rate.", "electronics", 159900, 30),
    ("SKU-1007", "无线鼠标", "Wireless Mouse", "静音按键，续航12个月。", "Silent clicks and 12-month battery life.", "electronics", 9900, 300),
    ("SKU-1008", "蓝牙音箱", "Bluetooth Speaker", "IPX7 防水，360度环绕音效。", "IPX7 waterproof with 360-degree sound.", "electronics", 24900, 88),
    ("SKU-1009", "降噪头戴耳机", "Noise Cancelling Over-Ear Headphones", "混合主动降噪，40小时续航。", "Hybrid active noise cancelling, 40-hour battery life.", "electronics", 79900, 45),
    ("SKU-1010", "笔记本电脑支架", "Laptop Stand", "铝合金可折叠，适配 11-17 英寸。", "Foldable aluminum alloy, fits 11-17 inch laptops.", "home", 12900, 100),
    ("SKU-1011", "保温杯 500ml", "Insulated Bottle 500ml", "316不锈钢，保温12小时。", "316 stainless steel, keeps warm for 12 hours.", "home", 8900, 260),
    ("SKU-1012", "记忆棉枕头", "Memory Foam Pillow", "慢回弹记忆棉，人体工学曲线。", "Slow-rebound memory foam with ergonomic contour.", "home", 16900, 130),
    ("SKU-1013", "纯棉床单", "Cotton Bed Sheet", "新疆长绒棉，亲肤透气。", "Long-staple cotton, soft and breathable.", "home", 19900, 90),
    ("SKU-1014", "空气炸锅 5L", "Air Fryer 5L", "可视窗口，8种预设菜单。", "Visible window with 8 preset menus.", "home", 39900, 55),
    ("SKU-1015", "扫地机器人", "Robot Vacuum Cleaner", "激光导航，自动集尘。", "Laser navigation with auto dust collection.", "home", 199900, 20),
    ("SKU-1016", "电动牙刷", "Electric Toothbrush", "声波震动，5种清洁模式。", "Sonic vibration with 5 cleaning modes.", "home", 22900, 140),
    ("SKU-1017", "棉质T恤", "Cotton T-Shirt", "精梳棉，透气舒适。", "Combed cotton, breathable and comfortable.", "apparel", 7900, 400),
    ("SKU-1018", "轻薄羽绒服", "Light Down Jacket", "90%白鸭绒，可收纳便携。", "90% white duck down, packable design.", "apparel", 59900, 80),
    ("SKU-1019", "轻量跑步鞋", "Lightweight Running Shoes", "缓震中底，透气飞织鞋面。", "Cushioned midsole with breathable knit upper.", "apparel", 45900, 110),
    ("SKU-1020", "双肩背包", "Backpack", "防泼水面料，可放15.6英寸电脑。", "Water-resistant fabric, fits 15.6-inch laptop.", "apparel", 18900, 150),
    ("SKU-1021", "《Python 编程从入门到实践》", "Python Crash Course", "Python 3 入门经典，含实战项目。", "A hands-on introduction to Python 3 with projects.", "books", 6900, 100),
    ("SKU-1022", "数据科学手册", "Data Science Handbook", "数据清洗、分析与可视化实战。", "Practical data cleaning, analysis and visualization.", "books", 8900, 70),
    ("SKU-1023", "儿童绘本套装", "Children's Picture Book Set", "精选30册，中英双语。", "30 bilingual picture books for children.", "books", 12800, 60),
    ("SKU-1024", "中性笔 0.5mm", "Gel Pen 0.5mm", "顺滑速干，10支装。", "Smooth quick-dry ink, pack of 10.", "books", 1990, 999),
    ("SKU-1025", "保湿面霜", "Moisturizing Cream", "玻尿酸保湿，适合干性肌肤。", "Hyaluronic acid moisturizer for dry skin.", "beauty", 12900, 200),
    ("SKU-1026", "防晒霜 SPF50", "Sunscreen SPF50", "清爽不油腻，防水防汗。", "Lightweight, waterproof and sweat-resistant.", "beauty", 9900, 180),
    ("SKU-1027", "洗发水", "Shampoo", "氨基酸配方，500ml。", "Amino acid formula, 500ml.", "beauty", 5900, 300),
    ("SKU-1028", "瑜伽垫", "Yoga Mat", "TPE 环保材质，6mm 加厚防滑。", "Eco-friendly TPE, 6mm thick non-slip.", "sports", 8900, 220),
    ("SKU-1029", "哑铃套装", "Dumbbell Set", "可调节重量，家用健身。", "Adjustable weights for home training.", "sports", 29900, 70),
    ("SKU-1030", "登山杖", "Trekking Poles", "碳纤维轻量，可伸缩。", "Lightweight carbon fiber, telescopic.", "sports", 15900, 95),
]

_CATEGORIES = ["electronics", "home", "apparel", "books", "beauty", "sports"]

_ORDERS = [
    (1, "ORD-1001", 1, "delivered", 29900, "SF1234567890", 1),
    (2, "ORD-1002", 1, "paid", 89900, None, 1),
    (3, "ORD-1003", 2, "cancelled", 4900, None, 0),
    (4, "ORD-1004", 1, "pending", 15900, None, 1),
    (5, "ORD-1005", 2, "shipped", 39900, "SF1234567891", 1),
    (6, "ORD-1006", 1, "refunded", 7900, None, 0),
    (7, "ORD-1007", 2, "delivered", 12900, "SF1234567892", 1),
    (8, "ORD-1008", 1, "paid", 24900, None, 1),
    (9, "ORD-1009", 2, "pending", 8900, None, 1),
    (10, "ORD-1010", 1, "shipped", 19900, "SF1234567893", 1),
    (11, "ORD-1011", 2, "delivered", 16900, "SF1234567894", 1),
    (12, "ORD-1012", 1, "delivered", 45900, "SF1234567895", 1),
]

_TICKETS = [
    (1, "TK-1001", 1, 1, "耳机有杂音", "收到的无线蓝牙耳机右耳有杂音，请处理。", "product", "open", "seed-ticket-1"),
    (2, "TK-1002", 1, 2, "申请退款", "智能手表买错了，申请退款。", "refund", "in_progress", "seed-ticket-2"),
    (3, "TK-1003", 2, 3, "物流太慢", "订单三天没有更新物流信息。", "delivery", "resolved", "seed-ticket-3"),
    (4, "TK-1004", 1, None, "账号无法登录", "始终提示密码错误，需要重置。", "account", "closed", "seed-ticket-4"),
    (5, "TK-1005", 2, 5, "包装破损", "包裹到货时外包装破损。", "product", "open", "seed-ticket-5"),
    (6, "TK-1006", 1, 4, "催发货", "下单两天了还没有发货。", "delivery", "in_progress", "seed-ticket-6"),
    (7, "TK-1007", 2, 7, "发票问题", "需要补开电子发票。", "other", "resolved", "seed-ticket-7"),
    (8, "TK-1008", 1, 8, "价格保护", "购买后第二天降价了。", "refund", "open", "seed-ticket-8"),
]

_KB_ARTICLES = [
    (1, "退换货政策", "Return & Refund Policy",
     "签收后 7 天内可申请无理由退货，商品需保持完好。定制商品不适用。收到退货后 3-5 个工作日原路退款。",
     "Within 7 days of delivery you can request a no-reason return if the item is in good condition. Customized items are excluded. Refunds are issued to the original payment method within 3-5 business days after we receive the return.",
     "returns", "退货,退款,退换,return,refund,7天"),
    (2, "物流配送", "Shipping & Delivery",
     "订单满 99 元包邮。工作日 16 点前下单当天发货，一般 3-5 个工作日送达，偏远地区加收 10 元。",
     "Free shipping on orders over 99 yuan. Orders placed before 16:00 on weekdays ship the same day and usually arrive in 3-5 business days. Remote areas have a 10 yuan surcharge.",
     "shipping", "物流,快递,配送,发货,shipping,delivery,tracking"),
    (3, "保修服务", "Warranty",
     "电子类商品提供 1 年保修。人为损坏、进水不在保修范围内。",
     "Electronic products carry a 1-year warranty. Physical damage and water damage are not covered.",
     "warranty", "保修,warranty,维修"),
    (4, "支付与账单", "Payment & Billing",
     "支持微信、支付宝和银行卡支付。付款失败请勿重复支付，可等待 30 分钟后重试或联系客服。",
     "We accept WeChat Pay, Alipay and bank cards. If a payment fails, do not pay twice; wait 30 minutes and retry or contact support.",
     "payment", "支付,付款,扣款,payment,billing"),
    (5, "账号安全", "Account Security",
     "忘记密码可在登录页点击忘记密码，通过绑定手机号验证后重置。客服不会索要短信验证码。",
     "If you forgot your password, click Forgot Password on the login page and verify via your bound phone number. Support will never ask for your SMS code.",
     "account", "账号,密码,登录,account,password,security"),
    (6, "电子发票", "E-Invoice",
     "电子发票将在确认收货后 3 个工作日内发送至下单邮箱。",
     "An e-invoice will be sent to your order email within 3 business days after delivery is confirmed.",
     "invoice", "发票,invoice"),
    (7, "取消订单", "Order Cancellation",
     "未发货订单可随时取消；已发货订单需签收后申请退货。",
     "Unshipped orders can be cancelled at any time. Shipped orders must be returned after delivery.",
     "cancellation", "取消,cancel,取消订单"),
    (8, "价格保护", "Price Protection",
     "购买后 7 天内商品降价可申请差价补偿，需提供订单号。",
     "If the price drops within 7 days of purchase, you can request a price match with your order number.",
     "price", "价格保护,差价,pricematch,price"),
    (9, "会员积分", "Member Points",
     "消费 1 元累计 1 积分，积分可在结算时抵扣，100 积分抵 1 元。",
     "Earn 1 point per yuan; 100 points can offset 1 yuan at checkout.",
     "membership", "积分,会员,points,membership"),
    (10, "配送范围", "Delivery Coverage",
     "全国大陆地区均可配送，港澳台及海外地区暂不支持。",
     "We deliver to mainland China only; Hong Kong, Macau, Taiwan and overseas are not supported.",
     "shipping", "配送范围,地区,coverage"),
    (11, "优惠券使用", "Coupon Usage",
     "每笔订单限用一张优惠券，优惠券不可叠加，过期不补。",
     "Only one coupon per order; coupons cannot be stacked and expire without extension.",
     "promotion", "优惠券,coupon,折扣"),
    (12, "客服联系方式", "Contact Support",
     "在线客服工作时间 9:00-21:00。紧急问题请拨打 400-800-1234。",
     "Online support hours are 9:00-21:00. For urgent issues call 400-800-1234.",
     "service", "客服,contact,support"),
]


def seed_database(conn: sqlite3.Connection) -> None:
    """Insert deterministic seed data when the database is empty."""
    existing = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing:
        return
    for uid, username, password, role, display in _USERS:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, role, display_name) VALUES (?, ?, ?, ?, ?)",
            (uid, username, hash_password(password), role, display),
        )
    for i, (sku, name_zh, name_en, dzh, den, cat, price, stock) in enumerate(_PRODUCTS):
        conn.execute(
            """INSERT INTO products (sku, name_zh, name_en, description_zh, description_en, category, price_cents, stock)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (sku, name_zh, name_en, dzh, den, cat, price, stock),
        )
    for i in range(31, 61):
        cat = _CATEGORIES[i % len(_CATEGORIES)]
        conn.execute(
            """INSERT INTO products (sku, name_zh, name_en, description_zh, description_en, category, price_cents, stock)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (f"SKU-{1000 + i}", f"标准商品 {i:02d}", f"Standard Product {i:02d}",
             f"标准商品目录条目 {i:02d}。", f"Standard catalog item {i:02d}.",
             cat, 1000 + i * 100, 10 + i),
        )
    for oid, order_no, uid, status, total, tracking, eligible in _ORDERS:
        conn.execute(
            """INSERT INTO orders (id, order_no, user_id, status, total_cents, tracking_no, refund_eligible)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (oid, order_no, uid, status, total, tracking, eligible),
        )
        pid = ((oid - 1) % 30) + 1
        price = conn.execute("SELECT price_cents FROM products WHERE id = ?", (pid,)).fetchone()[0]
        conn.execute(
            "INSERT INTO order_items (order_id, product_id, quantity, unit_price_cents) VALUES (?, ?, ?, ?)",
            (oid, pid, 1, price),
        )
    for tid, tno, uid, oid, subject, desc, cat, status, key in _TICKETS:
        conn.execute(
            """INSERT INTO tickets (id, ticket_no, user_id, order_id, subject, description, category, status, idempotency_key)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tid, tno, uid, oid, subject, desc, cat, status, key),
        )
    for uid, target_id, score, comment in [(1, 1, 5, "很好用"), (2, 2, 4, "非常满意")]:
        conn.execute(
            "INSERT INTO ratings (user_id, target_type, target_id, score, comment) VALUES (?, 'product', ?, ?, ?)",
            (uid, target_id, score, comment),
        )
    for row in _KB_ARTICLES:
        conn.execute(
            """INSERT INTO kb_articles (id, title_zh, title_en, content_zh, content_en, category, keywords)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            row,
        )
    conn.commit()


def init_db(db_path: str | os.PathLike | None = None, seed: bool = True) -> Path:
    """Create schema (idempotent) and optionally seed deterministic demo data."""
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        if seed:
            seed_database(conn)
        conn.commit()
    finally:
        conn.close()
    return path
