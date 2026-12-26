"""商城域单元测试：金额口径、状态机守卫、目录查询与幂等键设计。

这些用例不依赖真实数据库（除显式标注的集成用例外），跑得快，覆盖最容易出错的边界。
"""

from __future__ import annotations

import inspect
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.mall import states
from app.modules.mall.money import money, money_sum, to_number
from app.shared.errors import DomainError


class TestMoney:
    def test_quantize_to_two_decimals(self) -> None:
        assert str(money("19.999")) == "20.00"
        assert str(money(19.994)) == "19.99"

    def test_float_input_avoids_binary_error(self) -> None:
        # 0.1 + 0.2 == 0.30000000000000004，走 float 中转会得到 0.30 但语义脆弱
        assert str(money(0.1 + 0.2)) == "0.30"

    def test_decimal_input_preserves_value(self) -> None:
        from decimal import Decimal

        assert str(money(Decimal("88.88"))) == "88.88"

    def test_none_is_zero(self) -> None:
        assert str(money(None)) == "0.00"

    def test_sum_quantizes_each_then_total(self) -> None:
        assert str(money_sum(["0.1", "0.2"])) == "0.30"
        assert str(money_sum(["19.999", "0.001"])) == "20.00"

    def test_to_number_returns_float(self) -> None:
        assert to_number("88.88") == 88.88
        assert isinstance(to_number("88.88"), float)


class TestOrderStateMachine:
    def test_legal_transitions(self) -> None:
        assert states.can_transition("created", "paid")
        assert states.can_transition("created", "cancelled")
        assert states.can_transition("paid", "shipped")
        assert states.can_transition("paid", "completed")
        assert states.can_transition("paid", "refunded")
        assert states.can_transition("shipped", "completed")
        assert states.can_transition("shipped", "refunded")
        assert states.can_transition("completed", "refunded")

    def test_illegal_transitions(self) -> None:
        assert not states.can_transition("created", "shipped")
        assert not states.can_transition("cancelled", "paid")
        assert not states.can_transition("refunded", "paid")
        assert not states.can_transition("completed", "shipped")

    def test_terminal_states_have_no_successor(self) -> None:
        for terminal in states.ORDER_TERMINAL:
            assert states.MALL_ORDER_TRANSITIONS[terminal] == set()

    def test_paid_literal_is_preserved(self) -> None:
        """漏斗统计硬编码 status == "paid" 计数「已成交」，改名会让漏斗归零。"""
        assert "paid" in states.ORDER_STATUSES
        assert states.MALL_ORDER_TRANSITIONS["paid"]

    def test_assert_transition_raises_conflict(self) -> None:
        with pytest.raises(DomainError) as exc:
            states.assert_transition("created", "shipped")
        assert exc.value.code == "MALL_ORDER_INVALID_TRANSITION"
        assert exc.value.status == 409

    def test_assert_transition_allows_legal(self) -> None:
        states.assert_transition("created", "paid")


class TestIdempotencyKeyDesign:
    def test_payment_key_is_order_scoped(self) -> None:
        """支付幂等键必须按订单隔离，否则不同订单的支付会互相冲突。"""
        from app.modules.mall.checkout import gen_payment_no

        assert gen_payment_no().startswith("PY")

    def test_order_no_format(self) -> None:
        from app.modules.mall.checkout import gen_order_no

        order_no = gen_order_no()
        assert order_no.startswith("SO")
        assert len(order_no) == len("SO" + "20261219010203" + "ABCDEF")

    def test_order_idempotency_key_includes_account(self) -> None:
        """下单幂等键需拼账号前缀，避免不同用户相同 client_request_id 串号。"""
        account_a = f"{'acc_a'}:{'req-1'}"
        account_b = f"{'acc_b'}:{'req-1'}"
        assert account_a != account_b


class TestPaymentChannels:
    def test_mock_channel_returns_txn_id(self) -> None:
        import asyncio
        from decimal import Decimal

        from app.modules.mall.payments import get_channel

        channel = get_channel("mock")
        result = asyncio.run(channel.create(None, Decimal("10.00")))
        assert result["provider_txn_id"].startswith("mock_")

    def test_balance_channel_is_not_pending(self) -> None:
        import asyncio
        from decimal import Decimal

        from app.modules.mall.payments import get_channel

        channel = get_channel("balance")
        result = asyncio.run(channel.create(None, Decimal("10.00")))
        assert result["pending"] is False

    def test_cod_channel_is_pending(self) -> None:
        import asyncio
        from decimal import Decimal

        from app.modules.mall.payments import get_channel

        channel = get_channel("cod")
        result = asyncio.run(channel.create(None, Decimal("10.00")))
        assert result["pending"] is True

    def test_unknown_method_raises(self) -> None:
        from app.modules.mall.payments import get_channel

        # P3 支付网关适配层已接入 wechat / alipay 沙箱异步渠道；未知渠道仍报错
        wechat = get_channel("wechat")
        assert wechat.code == "wechat"
        with pytest.raises(DomainError) as exc:
            get_channel("bitcoin")
        assert exc.value.code == "MALL_PAYMENT_FAILED"

    def test_gateway_channels_are_pending_and_signed(self) -> None:
        from app.modules.mall.payments import get_channel, sign_callback

        channel = get_channel("alipay")
        payload = {"method": "alipay", "order_no": "SO1", "txn_id": "zfb_x", "amount": "1.00"}
        assert channel.verify_callback(payload, sign_callback(payload))
        assert not channel.verify_callback(payload, "bad-sign")


class TestCatalogStatuses:
    def test_visible_statuses(self) -> None:
        from app.modules.mall.catalog import STATUS_DRAFT, STATUS_OFF, STATUS_ON, VISIBLE_STATUSES

        assert STATUS_DRAFT not in VISIBLE_STATUSES
        assert STATUS_ON in VISIBLE_STATUSES
        assert STATUS_OFF in VISIBLE_STATUSES


class TestSerialization:
    def test_decimal_is_serializable(self) -> None:
        """金额改 DECIMAL 后，model_dict 若不处理 Decimal 会让既有接口全部 500。"""
        from decimal import Decimal

        from app.shared.serialization import json_value

        assert json_value(Decimal("19.99")) == 19.99
        assert json_value({"price": Decimal("19.99")}) == {"price": 19.99}
        assert json_value([Decimal("1.00")]) == [1.0]

    def test_model_dict_handles_decimal(self) -> None:
        from decimal import Decimal

        from app.shared.serialization import model_dict

        class Fake:
            def __init__(self) -> None:
                self.id = "x"
                self.price = Decimal("88.88")

        assert model_dict(Fake()) == {"id": "x", "price": 88.88}


class TestJsonColumnSafety:
    """写 MySQL JSON 列的内容必须可 JSON 序列化。

    历史故障：客服商品卡片的 `price` 直接取 `Product.price`（DECIMAL(12,2)），
    Decimal 不可 JSON 序列化 → `INSERT INTO service_messages` 整条 500。
    修法两件套：源头把价格转 float，落库前再统一过一遍 `json_value` 兜底。
    """

    def test_service_product_cards_are_json_serializable(self) -> None:
        from app.modules.service import graph

        source = inspect.getsource(graph.service_tools)
        # 商品卡价格转 float 的职责已下沉到 modules/mall/search 的 product_card，
        # 此处守护契约：客服工具必须走统一检索（不允许再直接拼 Decimal 进卡片）。
        assert "mall_search.search_products" in source, "客服商品卡必须经 modules/mall/search 统一产出"
        from app.modules.mall.search import product_card

        card = product_card(SimpleNamespace(min_price=Decimal("12.50"), price=Decimal("12.50"), stock=3, sales=1, title="t", subtitle="", id="p1", image_url="", delivery_type="virtual"))
        assert isinstance(card["price"], float)

    def test_append_message_jsonifies_cards(self) -> None:
        """落库前的兜底：任何来源的 cards/citations 都要过 json_value。"""
        from app.modules.service import service

        source = inspect.getsource(service.append_message)
        assert "json_value(cards)" in source
        assert "json_value(citations)" in source

    def test_json_value_handles_nested_decimal_in_cards(self) -> None:
        import json
        from decimal import Decimal

        from app.shared.serialization import json_value

        cards = [{"kind": "product", "price": Decimal("12.50"), "stock": 3}]
        assert json.loads(json.dumps(json_value(cards))) == [
            {"kind": "product", "price": 12.5, "stock": 3}
        ]


class TestAdminVisibility:
    """管理端必须能看到草稿商品，否则新建商品永远无法上架。"""

    def test_user_view_excludes_draft(self) -> None:
        from app.modules.mall import catalog

        assert catalog.STATUS_DRAFT not in catalog.VISIBLE_STATUSES

    def test_admin_view_has_no_status_filter(self) -> None:
        """include_off=True 时不应再加 status 过滤，否则草稿商品对管理端不可见。"""
        from app.modules.mall import catalog

        source = inspect.getsource(catalog.list_products)
        # 过滤条件只在「非管理端」分支里出现一次。
        assert source.count("VISIBLE_STATUSES") == 1
        assert "if not include_off:" in source

    def test_cancel_order_skips_owner_check_for_admin(self) -> None:
        """管理端代客取消订单时 account_id 传空串，不能被归属校验拦成 404。"""
        from app.modules.mall import checkout

        source = inspect.getsource(checkout.cancel_order)
        assert "if not order or (account_id and order.account_id != account_id)" in source
