import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { MallBanner } from "@salebot/types";

export function MallBannerCarousel({ banners, intervalSeconds = 5 }: { banners: MallBanner[]; intervalSeconds?: number }) {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    if (banners.length <= 1 || paused) return;
    const timer = window.setInterval(() => {
      setIndex((current) => (current + 1) % banners.length);
    }, Math.max(2, intervalSeconds) * 1000);
    return () => window.clearInterval(timer);
  }, [banners.length, intervalSeconds, paused]);

  if (!banners.length) return null;
  const safeIndex = index % banners.length;

  function openBanner(banner: MallBanner) {
    if (banner.link_type === "product" && banner.link_value) {
      navigate(`/mall/products/${encodeURIComponent(banner.link_value)}`);
    } else if (banner.link_type === "url" && banner.link_value) {
      if (banner.link_value.startsWith("/")) navigate(banner.link_value);
      else window.open(banner.link_value, "_blank", "noopener,noreferrer");
    }
  }

  return (
    <div
      className="mall-carousel"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      aria-label="商城活动轮播"
    >
      {banners.map((banner, i) => (
        <button
          type="button"
          key={banner.id}
          className={`mall-carousel-slide ${i === safeIndex ? "active" : ""}`}
          onClick={() => openBanner(banner)}
          aria-hidden={i !== safeIndex}
          tabIndex={i === safeIndex ? 0 : -1}
        >
          <img src={banner.image_url} alt={banner.title} />
        </button>
      ))}
      {banners.length > 1 ? (
        <>
          <button type="button" className="mall-carousel-arrow prev" aria-label="上一张" onClick={() => setIndex((safeIndex - 1 + banners.length) % banners.length)}>
            ‹
          </button>
          <button type="button" className="mall-carousel-arrow next" aria-label="下一张" onClick={() => setIndex((safeIndex + 1) % banners.length)}>
            ›
          </button>
          <div className="mall-carousel-dots">
            {banners.map((banner, i) => (
              <button
                type="button"
                key={banner.id}
                className={i === safeIndex ? "active" : ""}
                aria-label={`第 ${i + 1} 张：${banner.title}`}
                onClick={() => setIndex(i)}
              />
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}
