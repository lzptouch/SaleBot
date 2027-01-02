import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Badge, Button, Input } from "@salebot/ui";
import { mallApi } from "../api";

const SERVICE_NAV = [
  { label: "领券中心", to: "/mall/coupons" },
  { label: "拼团", to: "/mall/team" },
  { label: "砍价", to: "/mall/bargain" },
  { label: "签到", to: "/mall/sign" },
  { label: "抽奖", to: "/mall/luckdraw" },
  { label: "分销", to: "/mall/distribution" },
  { label: "提现", to: "/mall/withdraw" },
  { label: "我的收藏", to: "/mall/favorites" },
  { label: "会员与钱包", to: "/mall/member" },
  { label: "退款/售后", to: "/mall/refunds" },
  { label: "自提门店", to: "/mall/selffetch/shops" },
  { label: "发现", to: "/mall/content" },
];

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
      <div className="mall-toolbar-main">
        <Link to="/mall" className="mall-brand">
          <span className="mall-brand-mark" aria-hidden="true">S</span>
          <span className="mall-brand-text">SaleBot 优选商城</span>
        </Link>
        <form className="mall-search" onSubmit={submit}>
          <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="搜索商品、规格或关键词" aria-label="搜索商品" />
          <Button type="submit">搜索</Button>
        </form>
        <div className="mall-toolbar-primary">
          {action}
          <Button variant="secondary" onClick={() => navigate("/mall/orders")}>我的订单</Button>
          <Button onClick={() => navigate("/mall/cart")} aria-label={cartCount > 0 ? `购物车，${cartCount} 件商品` : "购物车"}>
            购物车 {cartCount > 0 ? <Badge tone="orange">{cartCount}</Badge> : null}
          </Button>
        </div>
      </div>
      <div className="mall-toolbar-nav" role="navigation" aria-label="商城服务">
        {SERVICE_NAV.map((item) => (
          <button type="button" className="mall-nav-pill" key={item.to} onClick={() => navigate(item.to)}>
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );
}
