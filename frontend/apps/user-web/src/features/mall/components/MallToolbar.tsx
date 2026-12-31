import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Badge, Button, Input } from "@salebot/ui";
import { mallApi } from "../api";

export function MallToolbar({
  keyword = "",
  onSearch,
  action,
}: {
  keyword?: string;
  onSearch?: (keyword: string) => void;
  action?: React.ReactNode;
}) {
  const navigate = useNavigate();
  const [text, setText] = useState(keyword);
  const [cartCount, setCartCount] = useState(0);

  useEffect(() => setText(keyword), [keyword]);
  useEffect(() => {
    let cancelled = false;
    mallApi.cart().then((cart) => {
      if (!cancelled) setCartCount((cart.items ?? []).reduce((sum, item) => sum + (item.valid === false ? 0 : item.quantity), 0));
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  function submit(event: FormEvent) {
    event.preventDefault();
    const keyword = text.trim();
    if (onSearch) onSearch(keyword);
    else navigate(`/mall${keyword ? `?q=${encodeURIComponent(keyword)}` : ""}`);
  }

  return (
    <div className="mall-toolbar">
      <Link to="/mall" className="mall-brand">SaleBot 优选商城</Link>
      <form className="mall-search" onSubmit={submit}>
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="搜索商品、规格或关键词" aria-label="搜索商品" />
        <Button type="submit">搜索</Button>
      </form>
      <div className="app-actions">
        {action}
        <Button variant="secondary" onClick={() => navigate("/mall/coupons")}>领券中心</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/team")}>拼团</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/bargain")}>砍价</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/sign")}>签到</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/luckdraw")}>抽奖</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/distribution")}>分销</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/withdraw")}>提现</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/favorites")}>我的收藏</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/member")}>会员与钱包</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/refunds")}>退款/售后</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/selffetch/shops")}>自提门店</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/content")}>发现</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/orders")}>我的订单</Button>
        <Button variant="secondary" onClick={() => navigate("/mall/cart")}>
          购物车 {cartCount > 0 ? <Badge tone="orange">{cartCount}</Badge> : null}
        </Button>
      </div>
    </div>
  );
}
