import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, errorText } from "../../../shared/message";

type Shop = { id: string; name: string; address: string; phone: string; business_hours: string; status: string };

export default function MallSelffetchShopsPage() {
  const navigate = useNavigate();
  const [enabled, setEnabled] = useState(false);
  const [shops, setShops] = useState<Shop[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    mallApi.selffetchShops()
      .then((data) => { setEnabled(Boolean(data.enabled)); setShops((data.items ?? []) as Shop[]); })
      .catch((err) => setError(errorText(err, "自提门店加载失败")))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>自提门店</h1><p>选择门店自提可免运费；下单时在结算页选择“门店自提”并指定具体门店，支付后在订单详情查看一次性核销码。</p></div>
        <Button variant="secondary" onClick={() => navigate("/mall/cart")}>去结算</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      {loading ? <Spinner label="正在加载自提门店…" /> : !enabled ? (
        <Card title="门店自提暂未开启"><p className="app-muted">当前仅支持快递配送，请联系商家了解自提服务。</p></Card>
      ) : shops.length ? (
        <div className="app-stack">
          {shops.map((shop) => (
            <Card key={shop.id} title={shop.name} actions={<Badge tone="green">可自提</Badge>}>
              <p>地址：{shop.address || "—"}</p>
              <p className="app-small app-muted">营业时间：{shop.business_hours || "以门店为准"} · 电话：{shop.phone || "—"}</p>
            </Card>
          ))}
        </div>
      ) : <Empty>暂无可自提门店</Empty>}
    </div>
  );
}
