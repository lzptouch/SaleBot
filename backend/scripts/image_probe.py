"""视觉模型并发阶梯标定（替代源系统 `test/tools/llm_probe.py --ramp`）。

对 SaleBot LLMGateway 的 `image_extract` 场景做阶梯并发探测，
统计时延、限流（LLMRateLimited）与失败率，并输出建议的 provider `max_concurrency`。

用法：
  cd backend && .venv/bin/python -m scripts.image_probe --ramp 1,2,4,8 --calls 6
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import statistics
import time

from PIL import Image, ImageDraw

from app.shared.llm import get_gateway


def make_data_url() -> str:
    img = Image.new("RGB", (480, 120), "white")
    ImageDraw.Draw(img).text((16, 40), "ORDER BUY AAPL:US SHARE 100 PRICE 180.5 AMOUNT 18050 USD", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"


async def probe_scene(scene: str, levels: list[int], calls: int) -> list[dict[str, float | int]]:
    url = make_data_url()
    gateway = get_gateway()
    specs = [p for p in gateway.providers if p.supports_scene(scene)]
    if not specs:
        raise SystemExit(f"未找到支持 scene={scene} 的 provider，请先在 LLM_PROVIDERS 中配置")
    print(f"[{scene}] provider={specs[0].name} model={specs[0].model} 当前 max_concurrency={specs[0].max_concurrency or gateway._limiter.default_concurrency}")

    results: list[dict[str, float | int]] = []
    for conc in levels:
        sem = asyncio.Semaphore(conc)
        latencies: list[float] = []
        throttled = 0
        errors = 0

        async def one(sem=sem, latencies=latencies) -> None:
            nonlocal throttled, errors
            async with sem:
                start = time.perf_counter()
                try:
                    from app.modules.vision.pipeline.agents.extractor import _build_messages

                    await gateway.chat(scene=scene, messages=_build_messages([url], {}), json_mode=True, max_tokens=2048, temperature=0.0)
                    latencies.append(time.perf_counter() - start)
                except Exception as exc:  # noqa: BLE001
                    if "concurrency" in str(exc) or "rpm" in str(exc) or "429" in str(exc):
                        throttled += 1
                    else:
                        errors += 1

        total_start = time.perf_counter()
        await asyncio.gather(*(one() for _ in range(calls)))
        wall = time.perf_counter() - total_start
        p50 = statistics.median(latencies) if latencies else 0.0
        p95 = sorted(latencies)[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0.0
        row = {"concurrency": conc, "calls": calls, "ok": len(latencies), "throttled": throttled, "errors": errors, "wall_s": round(wall, 2), "p50_s": round(p50, 2), "p95_s": round(p95, 2)}
        results.append(row)
        print(f"  conc={conc:2d} | ok={len(latencies)}/{calls} throttled={throttled} err={errors} | wall={wall:.2f}s p50={p50:.2f}s p95={p95:.2f}s")
        if throttled or errors:
            break

    safe = max((int(r["concurrency"]) for r in results if not r["throttled"] and not r["errors"]), default=0)
    recommended = max(1, int(safe * 0.8)) if safe else 1
    print(f"=> [{scene}] 最大无拒绝并发={safe}，建议回填 provider max_concurrency={recommended}（留 20% 余量）")
    return results


async def main() -> int:
    parser = argparse.ArgumentParser(description="视觉模型并发阶梯标定")
    parser.add_argument("--ramp", default="1,2,4,8", help="逗号分隔的并发阶梯")
    parser.add_argument("--calls", type=int, default=8, help="每档请求数")
    parser.add_argument("--scenes", default="image_extract")
    args = parser.parse_args()
    levels = [int(x) for x in args.ramp.split(",") if x.strip()]
    for scene in [s.strip() for s in args.scenes.split(",") if s.strip()]:
        await probe_scene(scene, levels, args.calls)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
