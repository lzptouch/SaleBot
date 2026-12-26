import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi } from "../api";
import { MallProductCard } from "../components/MallProductCard";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, type AnyRecord } from "../../../shared/message";

export default function MallFavoritesPage() {
  const navigate = useNavigate();
  const [favorites, setFavorites] = useState<AnyRecord[]>([]);
  const [history, setHistory] = useState<AnyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [favRes, hisRes] = await Promise.allSettled([mallApi.favorites(), mallApi.browseHistory(12)]);
      if (favRes.status === "fulfilled") setFavorites(favRes.value.items ?? []);
      if (hisRes.status === "fulfilled") setHistory(hisRes.value.items ?? []);
    } catch (err) {
      setError(errorText(err, "收藏加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function remove(productId: string) {
    try {
      await mallApi.removeFavorite(productId);
      setFavorites((rows) => rows.filter((row) => row.id !== productId));
      setNotice("已取消收藏");
    } catch (err) {
      setError(errorText(err, "取消收藏失败"));
    }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      {history.length ? (
        <Card title="最近浏览">
          <div className="mall-history-strip">
            {history.map((item) => (
              <Link to={`/mall/products/${item.id}`} key={item.id} className="mall-history-item">
                {item.image_url ? <img src={item.image_url} alt={item.title} /> : <div className="mall-thumb-placeholder">{item.title?.slice(0, 1)}</div>}
                <span>{item.title}</span>
                <small>¥{Number(item.price ?? 0).toFixed(2)}</small>
              </Link>
            ))}
          </div>
        </Card>
      ) : null}

      <Card
        title={`我的收藏${favorites.length ? `（${favorites.length}）` : ""}`}
        actions={<Button variant="secondary" onClick={() => navigate("/mall")}>继续逛商城</Button>}
      >
        {loading ? <Spinner label="正在加载收藏…" /> : favorites.length ? (
          <div className="mall-grid-4">
            {favorites.map((product) => (
              <div key={product.id} className="mall-favorite-cell">
                <MallProductCard product={product as never} />
                <Button type="button" variant="secondary" onClick={() => void remove(product.id)}>取消收藏</Button>
              </div>
            ))}
          </div>
        ) : (
          <Empty>还没有收藏商品，浏览商品详情页点击「收藏」即可加入</Empty>
        )}
      </Card>
    </div>
  );
}

export function FavoriteButton({ productId, favorited, count, onChanged }: { productId: string; favorited: boolean; count: number; onChanged?: (favorited: boolean, count: number) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [state, setState] = useState({ favorited, count });

  async function toggle() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = state.favorited
        ? await mallApi.removeFavorite(productId)
        : await mallApi.addFavorite(productId);
      setState({ favorited: result.favorited, count: result.favorite_count });
      onChanged?.(result.favorited, result.favorite_count);
    } catch (err) {
      setError(errorText(err, "操作失败"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="mall-favorite-btn">
      <Button type="button" variant="secondary" disabled={busy} onClick={() => void toggle()}>
        {state.favorited ? "❤️ 已收藏" : "🤍 收藏"} {state.count > 0 ? `(${state.count})` : ""}
      </Button>
      {error ? <span className="app-small app-muted">{error}</span> : null}
    </span>
  );
}
