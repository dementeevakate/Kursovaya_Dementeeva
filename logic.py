"""Чистая бизнес-логика симулятора. Не зависит от Flask и SQLite."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR, InvalidOperation


@dataclass(frozen=True)
class ItemInput:
    product_id: int
    name: str
    cost_cents: int
    base_price_cents: int
    base_demand: int
    stock: int
    purchase_qty: int
    price_cents: int
    marketing_cents: int


def parse_money_to_cents(value: str, field_name: str = "Сумма") -> int:
    """Преобразует рубли в целые копейки, не используя двоичный float."""
    try:
        raw = str(value).strip().replace(" ", "").replace("\u00a0", "").replace(",", ".")
        amount = Decimal(raw)
        if not amount.is_finite() or amount < 0:
            raise ValueError
        quantized = amount.quantize(Decimal("0.01"))
        if quantized != amount:
            raise ValueError
        return int(quantized * 100)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"Поле «{field_name}»: укажите неотрицательную сумму с точностью до копеек")


def money_to_text(cents: int) -> str:
    sign = "−" if cents < 0 else ""
    value = abs(int(cents))
    rubles, kopecks = divmod(value, 100)
    grouped = f"{rubles:,}".replace(",", " ")
    return f"{sign}{grouped},{kopecks:02d} ₽"


def calculate_item(item: ItemInput) -> dict:
    """Рассчитывает спрос, продажи, потерянный спрос и остаток для одного товара."""
    if item.cost_cents < 0 or item.base_price_cents <= 0 or item.base_demand < 0 or item.stock < 0:
        raise ValueError(f"Некорректные базовые параметры товара «{item.name}»")
    if item.purchase_qty < 0:
        raise ValueError(f"Закупка товара «{item.name}» не может быть отрицательной")
    if item.price_cents <= 0:
        raise ValueError(f"Цена товара «{item.name}» должна быть больше нуля")
    if item.marketing_cents < 0:
        raise ValueError(f"Маркетинг товара «{item.name}» не может быть отрицательным")

    # M хранится в копейках. 0,02 × M рублей = M_копеек / 5000.
    raw_demand = (Decimal(item.base_demand) * Decimal(item.base_price_cents) / Decimal(item.price_cents)
                  + Decimal(item.marketing_cents) / Decimal(5000))
    demand = int(raw_demand.to_integral_value(rounding=ROUND_FLOOR))
    demand = min(demand, 5 * item.base_demand)
    available = item.stock + item.purchase_qty
    sales = min(demand, available)
    lost_demand = max(0, demand - sales)
    ending_stock = available - sales
    revenue_cents = item.price_cents * sales
    purchase_cost_cents = item.cost_cents * item.purchase_qty
    product_profit_cents = (item.price_cents - item.cost_cents) * sales - item.marketing_cents
    return {
        "product_id": item.product_id, "name": item.name, "demand": demand,
        "sales": sales, "lost_demand": lost_demand, "ending_stock": ending_stock,
        "revenue_cents": revenue_cents, "purchase_cost_cents": purchase_cost_cents,
        "product_profit_cents": product_profit_cents,
        "purchase_qty": item.purchase_qty, "price_cents": item.price_cents,
        "marketing_cents": item.marketing_cents, "cost_cents": item.cost_cents,
    }


def calculate_week(start_cash_cents: int, fixed_expenses_cents: int, items: list[ItemInput]) -> dict:
    """Полностью рассчитывает ход. При нехватке средств ничего не выполняется."""
    if start_cash_cents < 0 or fixed_expenses_cents < 0:
        raise ValueError("Деньги и общие расходы не могут быть отрицательными")
    if not items:
        raise ValueError("В игре должен быть хотя бы один товар")
    purchase_total = sum(i.cost_cents * i.purchase_qty for i in items)
    marketing_total = sum(i.marketing_cents for i in items)
    total_before_revenue = purchase_total + marketing_total + fixed_expenses_cents
    if total_before_revenue > start_cash_cents:
        raise ValueError(
            "Недостаточно денег на начало недели: закупки, маркетинг и общие расходы "
            f"составляют {money_to_text(total_before_revenue)}, доступно {money_to_text(start_cash_cents)}. "
            "Ход не проведён."
        )
    rows = [calculate_item(item) for item in items]
    revenue_total = sum(row["revenue_cents"] for row in rows)
    profit_total = sum((i.price_cents - i.cost_cents) * row["sales"] - i.marketing_cents
                       for i, row in zip(items, rows)) - fixed_expenses_cents
    ending_cash = start_cash_cents - total_before_revenue + revenue_total
    inventory_value = sum(row["ending_stock"] * row["cost_cents"] for row in rows)
    return {
        "items": rows, "purchase_total_cents": purchase_total,
        "marketing_total_cents": marketing_total, "fixed_expenses_cents": fixed_expenses_cents,
        "revenue_total_cents": revenue_total, "profit_total_cents": profit_total,
        "ending_cash_cents": ending_cash, "inventory_value_cents": inventory_value,
        "spent_before_revenue_cents": total_before_revenue,
    }
