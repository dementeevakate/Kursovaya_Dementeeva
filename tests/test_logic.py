import pytest
from logic import ItemInput, calculate_item, calculate_week, parse_money_to_cents


def acceptance_item(qty=5):
    return ItemInput(product_id=1, name="Тестовый товар", cost_cents=5000,
                     base_price_cents=10000, base_demand=10, stock=2,
                     purchase_qty=qty, price_cents=10000, marketing_cents=0)


def test_shortage_acceptance_case():
    result = calculate_item(acceptance_item())
    assert result["demand"] == 10
    assert result["sales"] == 7
    assert result["lost_demand"] == 3
    assert result["ending_stock"] == 0


def test_cash_and_profit_acceptance_case():
    result = calculate_week(100000, 0, [acceptance_item()])
    assert result["ending_cash_cents"] == 145000
    assert result["profit_total_cents"] == 35000
    assert result["revenue_total_cents"] == 70000


def test_insufficient_money_rejects_all_week():
    item_a = acceptance_item(qty=10)
    item_b = ItemInput(2, "Второй", 8000, 15000, 7, 10, 10, 15000, 0)
    item_c = ItemInput(3, "Третий", 3000, 7000, 12, 10, 10, 7000, 0)
    with pytest.raises(ValueError, match="Недостаточно денег"):
        calculate_week(100000, 0, [item_a, item_b, item_c])


def test_demand_is_capped_at_five_times_base():
    item = ItemInput(1, "Товар", 100, 100000, 10, 1000, 0, 1, 0)
    assert calculate_item(item)["demand"] == 50


def test_money_parser_rejects_more_than_two_decimals():
    assert parse_money_to_cents("123,45") == 12345
    with pytest.raises(ValueError):
        parse_money_to_cents("1.234")
